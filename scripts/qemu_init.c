// First program of the boot test. Loads a policy, starts itself the way Android starts its second stage
// (that is when KernelSU changes the policy), then loads the early modules in their order.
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

int main(int argc, char **argv)
{
	char name[256];
	FILE *list;
	int bad = 0, count = 0;

	mkdir("/dev", 0755);
	mknod("/dev/ttyAMA0", S_IFCHR | 0600, makedev(204, 64));
	out = open("/dev/ttyAMA0", O_RDWR | O_NOCTTY);
	if (argc < 2 || strcmp(argv[1], "second_stage")) {
		say("\nTEST first stage\n");
		mkdir("/proc", 0755);
		mkdir("/sys", 0755);
		mount("proc", "/proc", "proc", 0, "");
		mount("sysfs", "/sys", "sysfs", 0, "");
		mount("selinuxfs", "/sys/fs/selinux", "selinuxfs", 0, "");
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
		say("TEST finished\n");
	}
	sleep(1);
	reboot(RB_POWER_OFF);
	return 0;
}
