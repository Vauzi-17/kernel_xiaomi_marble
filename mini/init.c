// SPDX-License-Identifier: GPL-2.0-only
/*
 * Tiny init for the first 6.6 and 6.18 boots on marble: load modules, open a shell on USB serial.
 *
 * It never mounts a partition. The only thing written to storage is the kernel log, into the
 * phone's own `oops` partition. If nobody creates /keep within
 * TIME_LIMIT seconds the phone goes back to fastboot by itself.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/reboot.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define TIME_LIMIT 900
#define USB_WAIT 20
#define SSUSB "/sys/bus/platform/devices/a600000.ssusb/mode"
#define ANDROID_INIT "/init.android"
#define GADGET "/config/usb_gadget/g1"

static void say(const char *fmt, ...)
{
	char buf[512];
	int fd = open("/dev/kmsg", O_WRONLY | O_CLOEXEC), n;
	va_list ap;

	n = snprintf(buf, sizeof(buf), "<4>mini: ");
	va_start(ap, fmt);
	n += vsnprintf(buf + n, sizeof(buf) - n, fmt, ap);
	va_end(ap);
	if (n >= (int)sizeof(buf))
		n = sizeof(buf) - 1;
	if (fd >= 0) {
		write(fd, buf, n);
		close(fd);
	}
}

static int put(const char *path, const char *text)
{
	int fd = open(path, O_WRONLY | O_CLOEXEC), ret = 0;

	if (fd < 0)
		return -errno;
	if (write(fd, text, strlen(text)) < 0)
		ret = -errno;
	close(fd);
	return ret;
}

static char *slurp(const char *path)
{
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	size_t len = 0, cap = 1 << 16;
	char *buf;
	ssize_t n;

	if (fd < 0)
		return NULL;
	buf = malloc(cap + 1);
	while ((n = read(fd, buf + len, cap - len)) > 0) {
		len += n;
		if (len == cap)
			buf = realloc(buf, (cap *= 2) + 1);
	}
	close(fd);
	buf[len] = 0;
	return buf;
}

/* ---- modules ---- */

static char loaded[1024][64];
static int nloaded, nfailed;
static char *deps;

static void key(char *out, const char *path)
{
	const char *base = strrchr(path, '/');
	size_t i;

	base = base ? base + 1 : path;
	for (i = 0; base[i] && i < 63; i++)
		out[i] = base[i] == '-' ? '_' : base[i];
	out[i] = 0;
	if (i > 3 && !strcmp(out + i - 3, ".ko"))
		out[i - 3] = 0;
}

static int insert(const char *path, const char *params)
{
	char name[64];
	int fd, i, ret;

	key(name, path);
	for (i = 0; i < nloaded; i++)
		if (!strcmp(loaded[i], name))
			return 0;
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0) {
		say("module %s: %s", path, strerror(errno));
		return -1;
	}
	ret = syscall(SYS_finit_module, fd, params, 0);
	if (ret && errno == EEXIST)
		ret = 0;
	if (ret) {
		say("module %s failed: %s", name, strerror(errno));
		nfailed++;
	}
	close(fd);
	/* Remember failures too, so that a module is tried once. */
	if (nloaded < 1024)
		strcpy(loaded[nloaded++], name);
	return ret;
}

/*
 * Options for a module: "module.option" words from the kernel command line, as Android's
 * init does (the bootloader names the display panel this way), then our own, which win.
 */
static const char *params_for(const char *name, const char *own)
{
	static char out[4096];
	char *cmdline = slurp("/proc/cmdline"), *save, *t, *dot, have[64];
	size_t n = 0;

	out[0] = 0;
	for (t = cmdline ? strtok_r(cmdline, " \n", &save) : NULL; t; t = strtok_r(NULL, " \n", &save)) {
		dot = strchr(t, '.');
		if (!dot || strcspn(t, "=") < (size_t)(dot - t))
			continue;
		*dot = 0;
		key(have, t);
		if (!strcmp(have, name) && n + strlen(dot + 1) + 2 < sizeof(out))
			n += sprintf(out + n, "%s ", dot + 1);
	}
	free(cmdline);
	/* A crash must restart the phone, not park it in the memory dump mode. */
	if (!strcmp(name, "qcom_dload_mode"))
		own = "download_mode=0";
	snprintf(out + n, sizeof(out) - n, "%s", own);
	if (out[0])
		say("module %s options: %s", name, out);
	return out;
}

/* Load one module after its dependencies; modules.dep lists the deepest one last. */
static void load(const char *module)
{
	char want[64], have[64], line[8192], *p, *end, *tok[128], *save;
	int n = 0;

	key(want, module);
	for (p = deps; p && *p; p = end + 1) {
		end = strchr(p, '\n');
		if (!end)
			break;
		if (end - p >= (long)sizeof(line))
			continue;
		memcpy(line, p, end - p);
		line[end - p] = 0;
		char *colon = strchr(line, ':');
		if (!colon)
			continue;
		*colon = 0;
		key(have, line);
		if (strcmp(have, want))
			continue;
		tok[n++] = line;
		for (char *t = strtok_r(colon + 1, " ", &save); t && n < 128; t = strtok_r(NULL, " ", &save))
			tok[n++] = t;
		while (n--) {
			key(have, tok[n]);
			insert(tok[n], params_for(have, ""));
		}
		return;
	}
	say("module %s is not in modules.dep", want);
}

static void load_list(const char *path)
{
	char *text = slurp(path), *save, *t;

	if (!text) {
		say("no %s", path);
		return;
	}
	for (t = strtok_r(text, " \r\n", &save); t; t = strtok_r(NULL, " \r\n", &save))
		if (*t != '#')
			load(t);
	free(text);
	say("%s done: %d modules tried, %d failed", path, nloaded, nfailed);
}

/* ---- devices (this kernel has no devtmpfs) ---- */

static char oops_node[64];

static void make_nodes(const char *dir, mode_t type)
{
	DIR *d = opendir(dir);
	struct dirent *e;

	while (d && (e = readdir(d))) {
		char path[300], node[160], *ev, *name, *p;
		unsigned maj, min;

		if (sscanf(e->d_name, "%u:%u", &maj, &min) != 2)
			continue;
		snprintf(path, sizeof(path), "%s/%s/uevent", dir, e->d_name);
		ev = slurp(path);
		name = ev ? strstr(ev, "DEVNAME=") : NULL;
		if (name) {
			name += 8;
			name[strcspn(name, "\n")] = 0;
			snprintf(node, sizeof(node), "/dev/%s%s", type == S_IFBLK ? "block/" : "", name);
			for (p = node + 5; (p = strchr(p, '/')); *p++ = '/') {
				*p = 0;
				mkdir(node, 0755);
			}
			mknod(node, type | 0600, makedev(maj, min));
			if (type == S_IFBLK && strstr(name + strlen(name) + 1, "PARTNAME=oops\n"))
				snprintf(oops_node, sizeof(oops_node), "%s", node);
		}
		free(ev);
	}
	if (d)
		closedir(d);
}

static void nodes(void)
{
	make_nodes("/sys/dev/block", S_IFBLK);
	make_nodes("/sys/dev/char", S_IFCHR);
}

/* Keep the kernel log across restarts, in the partition the ROM uses for the same thing. */
static void start_oops_log(void)
{
	char arg[128];

	if (!oops_node[0]) {
		say("no oops partition, storage is not up");
		return;
	}
	load("mtd");
	snprintf(arg, sizeof(arg), "block2mtd=%s,2097152", oops_node);
	insert("/extra/block2mtd.ko", params_for("block2mtd", arg));
	insert("/extra/mtdoops.ko", params_for("mtdoops",
		"mtddev=0 record_size=2097152 dump_oops=1 fingerprint=marble-mini"));
	say("log partition %s", oops_node);
}

/* ---- USB serial ---- */

static int find_udc(char *out, size_t size)
{
	DIR *d = opendir("/sys/class/udc");
	struct dirent *e;
	int found = 0;

	while (d && (e = readdir(d)))
		if (e->d_name[0] != '.' && strncmp(e->d_name, "dummy", 5)) {
			snprintf(out, size, "%s", e->d_name);
			found = 1;
		}
	if (d)
		closedir(d);
	return found;
}

static int wait_udc(char *udc, size_t size)
{
	for (int i = 0; i < USB_WAIT * 2; i++) {
		put(SSUSB, "peripheral");
		if (find_udc(udc, size))
			return 1;
		usleep(500000);
	}
	return 0;
}

static int start_usb(void)
{
	char udc[64];
	int ret;

	load_list("/usb.load");
	if (!wait_udc(udc, sizeof(udc))) {
		say("no USB controller yet, loading the full recovery list");
		load_list("/lib/modules/modules.load.recovery");
		if (!wait_udc(udc, sizeof(udc))) {
			say("no USB controller");
			return -1;
		}
	}
	mkdir("/config", 0755);
	mount("configfs", "/config", "configfs", 0, NULL);
	mkdir(GADGET, 0755);
	put(GADGET "/idVendor", "0x0525");
	put(GADGET "/idProduct", "0xa4a7");
	/* Composite with an interface association: Windows then binds its own serial driver. */
	put(GADGET "/bDeviceClass", "0xef");
	put(GADGET "/bDeviceSubClass", "2");
	put(GADGET "/bDeviceProtocol", "1");
	mkdir(GADGET "/strings/0x409", 0755);
	put(GADGET "/strings/0x409/manufacturer", "marble");
	put(GADGET "/strings/0x409/product", "marble mini shell");
	put(GADGET "/strings/0x409/serialnumber", "marble-mini");
	mkdir(GADGET "/configs/c.1", 0755);
	mkdir(GADGET "/functions/acm.usb0", 0755);
	symlink(GADGET "/functions/acm.usb0", GADGET "/configs/c.1/acm.usb0");
	ret = put(GADGET "/UDC", udc);
	say("USB serial on %s: %s", udc, ret ? strerror(-ret) : "ok");
	nodes();
	return ret;
}

static pid_t shell(void)
{
	pid_t pid = fork();

	if (pid)
		return pid;
	setsid();
	int fd = open("/dev/ttyGS0", O_RDWR);
	if (fd < 0) {
		sleep(1);
		_exit(1);
	}
	ioctl(fd, TIOCSCTTY, 1);
	for (int i = 0; i < 3; i++)
		dup2(fd, i);
	setenv("PATH", "/bin", 1);
	setenv("HOME", "/", 1);
	setenv("PS1", "mini# ", 1);
	execl("/bin/busybox", "sh", "-i", NULL);
	_exit(1);
}

static void to_fastboot(void)
{
	sync();
	syscall(SYS_reboot, LINUX_REBOOT_MAGIC1, LINUX_REBOOT_MAGIC2,
		LINUX_REBOOT_CMD_RESTART2, "bootloader");
}

static long uptime(void)
{
	struct timespec t;

	clock_gettime(CLOCK_BOOTTIME, &t);
	return t.tv_sec;
}

/*
 * mtdoops cannot write during a panic, so also copy the kernel log to one 2 MB record of the
 * `oops` partition all the time. Runs until the phone restarts or the record is full.
 */
static void stream_log(int record)
{
	static char page[4096] __attribute__((aligned(4096)));
	static char rec[8192 + 1];
	off_t pos = record * 2097152L, end = pos + 2097152L;
	int in, out, dirty = 0;
	size_t used = 8;

	in = open("/dev/kmsg", O_RDONLY | O_NONBLOCK | O_CLOEXEC);
	out = open(oops_node, O_WRONLY | O_DIRECT | O_SYNC | O_CLOEXEC);
	memset(page, 0xff, 8); /* mtdoops: this record is free */
	while (in >= 0 && out >= 0) {
		ssize_t n = read(in, rec, sizeof(rec) - 1);

		if (n < 0 && errno == EPIPE)
			continue;
		if (n < 0 && errno != EAGAIN)
			_exit(0); /* the SELinux policy is loaded, logd takes over */
		if (n <= 0) {
			if (dirty)
				pwrite(out, page, sizeof(page), pos);
			dirty = 0;
			usleep(5000);
			continue;
		}
		rec[n] = 0;
		/* "priority,number,microseconds,...;text" */
		char *text = strchr(rec, ';'), line[1200], *p = strchr(rec, ',');
		long long us = p && (p = strchr(p + 1, ',')) ? atoll(p + 1) : 0;

		if (!text)
			continue;
		text[1 + strcspn(text + 1, "\n")] = 0;
		int len = snprintf(line, sizeof(line), "[%5lld.%06lld] %.1100s\n", us / 1000000, us % 1000000, text + 1);

		for (int i = 0; i < len; i++) {
			page[used++] = line[i];
			dirty = 1;
			if (used == sizeof(page)) {
				pwrite(out, page, sizeof(page), pos);
				memset(page, 0, sizeof(page));
				used = dirty = 0;
				pos += sizeof(page);
				if (pos >= end)
					_exit(0);
			}
		}
	}
	_exit(1);
}

/*
 * In front of Android's own init this program only sets up the log, so that the kernel log
 * of a failed first stage survives. That init mounts /proc and /sys itself.
 */
static void start_android(char **argv)
{
	say("starting Android's init after %ld s", uptime());
	umount("/sys");
	umount("/proc");
	argv[0] = "/init";
	execv(ANDROID_INIT, argv);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	say("%s: %s", ANDROID_INIT, strerror(errno));
}

int main(int argc, char **argv)
{
	pid_t sh = -1;

	if (argc == 3 && !strcmp(argv[1], "stream")) {
		/* Started again by the recovery, because the first copy ends with the SELinux policy. */
		snprintf(oops_node, sizeof(oops_node), "%s", argv[2]);
		stream_log(6);
	}
	if (getpid() != 1) {
		/* Called from the shell as "fastboot". */
		to_fastboot();
		return 1;
	}
	mkdir("/proc", 0755);
	mkdir("/sys", 0755);
	mkdir("/dev", 0755);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	mknod("/dev/kmsg", S_IFCHR | 0600, makedev(1, 11));
	mknod("/dev/null", S_IFCHR | 0666, makedev(1, 3));
	put("/proc/sys/kernel/panic", "10");
	put("/proc/sys/kernel/printk_devkmsg", "on");
	say("started");
	if (!access("/bin/busybox", X_OK) && fork() == 0) {
		execl("/bin/busybox", "busybox", "--install", "-s", "/bin", NULL);
		_exit(1);
	}
	deps = slurp("/lib/modules/modules.dep");
	load_list("/lib/modules/modules.load");
	/* UFS probes asynchronously. */
	for (int i = 0; i < 100 && !oops_node[0]; i++) {
		nodes();
		if (!oops_node[0])
			usleep(100000);
	}
	start_oops_log();
	if (oops_node[0] && fork() == 0)
		stream_log(7);
	if (!access(ANDROID_INIT, X_OK))
		start_android(argv);
	/* USB may not work, so the checks also run on their own and end up in the kernel log. */
	if (!access("/report.sh", R_OK) && fork() == 0) {
		setenv("PATH", "/bin", 1);
		execl("/bin/busybox", "sh", "/report.sh", NULL);
		_exit(1);
	}
	start_usb();
	say("up after %ld s", uptime());
	for (;;) {
		if (sh <= 0)
			sh = shell();
		for (pid_t pid; (pid = waitpid(-1, NULL, WNOHANG)) > 0;)
			if (pid == sh)
				sh = -1;
		if (uptime() > TIME_LIMIT && access("/keep", F_OK)) {
			say("time limit reached, going to fastboot");
			to_fastboot();
		}
		sleep(1);
	}
}
