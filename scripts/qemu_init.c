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

// The module that takes the sleep apart, tried on the PCI host bridge. Step 2 has to refuse the sleep (EBUSY).
static void sleep_test(void)
{
	int fd = open("/modules/marble_sleep_test.ko", O_RDONLY | O_CLOEXEC);
	char step[2] = "0";

	if (fd < 0)
		return;
	int rc = syscall(SYS_finit_module, fd, "device=0000:00:00.0 pause_ms=50", 0) ? errno : 0;
	close(fd);
	say("TEST sleep module: %s\n", rc ? strerror(rc) : "ok");
	for (int i = 1; !rc && i <= 5; i++) {
		step[0] = '0' + i;
		put("/sys/module/marble_sleep_test/parameters/step", step);
		int level = put("/sys/power/pm_test", i == 1 ? "devices" : i == 2 ? "none" : "platform");
		int slept = put("/sys/power/state", "freeze");
		say("TEST sleep step %d: pm_test %s, sleep %s\n", i, strerror(level), strerror(slept));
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
