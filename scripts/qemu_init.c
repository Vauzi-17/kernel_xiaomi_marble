// First program of the boot test. Goes through the three steps of Android's init: KernelSU runs its own small
// program before the second step (selinux_setup) and changes the policy at the third (second_stage).
// Then it loads the early modules in their order.
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <unistd.h>

static int out;

static void say(const char *format, ...)
{
	va_list args;
	va_start(args, format);
	vdprintf(out, format, args);
	va_end(args);
}

static void load_policy(void)
{
	static char data[1 << 20];
	int in = open("/policy", O_RDONLY), sel;
	ssize_t size = read(in, data, sizeof(data));

	sel = open("/sys/fs/selinux/load", O_RDWR);
	ssize_t done = sel < 0 ? -1 : write(sel, data, size);
	say("TEST policy %zd of %zd bytes, errno %d\n", done, size, done == size ? 0 : errno);
}

static int put(const char *path, const char *text)
{
	int fd = open(path, O_WRONLY), rc = 0;

	if (fd < 0 || write(fd, text, strlen(text)) < 0)
		rc = errno;
	if (fd >= 0)
		close(fd);
	return rc;
}

// The module that takes the sleep apart. With "stop" the sleep has to end with EBUSY.
static void sleep_test(void)
{
	static const struct { const char *stop, *phase, *only, *skip, *level; } steps[] = {
		{ "1", "1", "", "zzz", "none" },
		{ "1", "1", "zzz", "", "none" },
		{ "0", "2", "zzz", "", "platform" },
		{ "0", "2", "", "zzz", "platform" },
	};
	int fd = open("/modules/marble_sleep_test.ko", O_RDONLY | O_CLOEXEC);

	if (fd < 0)
		return;
	int rc = syscall(SYS_finit_module, fd, "awake=1 pause_ms=20", 0) ? errno : 0;
	close(fd);
	say("TEST sleep module: %s\n", rc ? strerror(rc) : "ok");
	for (size_t i = 0; !rc && i < sizeof(steps) / sizeof(*steps); i++) {
		put("/sys/module/marble_sleep_test/parameters/stop", steps[i].stop);
		put("/sys/module/marble_sleep_test/parameters/phase", steps[i].phase);
		put("/sys/module/marble_sleep_test/parameters/only", *steps[i].only ? steps[i].only : "\n");
		put("/sys/module/marble_sleep_test/parameters/skip", *steps[i].skip ? steps[i].skip : "\n");
		int level = put("/sys/power/pm_test", steps[i].level);
		int slept = put("/sys/power/state", "freeze");
		say("TEST sleep step %zu: pm_test %s, sleep %s\n", i + 1, strerror(level), strerror(slept));
	}
}

int main(int argc, char **argv)
{
	char name[256];
	FILE *list;
	int bad = 0, count = 0;

	mkdir("/dev", 0755);
	mknod("/dev/ttyAMA0", S_IFCHR | 0600, makedev(204, 64));
	out = open("/dev/ttyAMA0", O_RDWR | O_NOCTTY);
	if (argc < 2) {
		say("\nTEST first stage\n");
		mkdir("/proc", 0755);
		mkdir("/sys", 0755);
		mount("proc", "/proc", "proc", 0, "");
		mount("sysfs", "/sys", "sysfs", 0, "");
		mount("selinuxfs", "/sys/fs/selinux", "selinuxfs", 0, "");
		execl("/system/bin/init", "/system/bin/init", "selinux_setup", NULL);
		say("TEST selinux_setup did not start, errno %d\n", errno);
	} else if (!strcmp(argv[1], "selinux_setup")) {
		say("TEST selinux_setup\n");
		load_policy();
		execl("/system/bin/init", "/system/bin/init", "second_stage", NULL);
		say("TEST second stage did not start, errno %d\n", errno);
	} else {
		say("TEST second stage\n");
		sleep(2);
		list = fopen("/modules/order", "r");
		while (list && fgets(name, sizeof(name), list)) {
			char path[300];
			name[strcspn(name, "\n")] = 0;
			snprintf(path, sizeof(path), "/modules/%s", name);
			int fd = open(path, O_RDONLY | O_CLOEXEC);
			int rc = syscall(SYS_finit_module, fd, "", 0) ? errno : 0;
			close(fd);
			count++;
			bad += rc != 0;
			say("TEST module %d %s: %s\n", count, name, rc ? strerror(rc) : "ok");
		}
		say("TEST modules %d, refused %d\n", count, bad);
		sleep(4);
		sleep_test();
		say("TEST finished\n");
	}
	sleep(1);
	reboot(RB_POWER_OFF);
	return 0;
}
