// SPDX-License-Identifier: GPL-2.0-only
/*
 * Writes a known pattern to the scratch partition recovery_b and compares it.
 *
 *   write-check write SEED     four threads, mixed sizes and orders, one through the page cache
 *   write-check verify SEED    read everything from the storage and compare; opens read-only
 *   write-check same LABEL     write one block of another partition back unchanged; must be refused
 *
 * Every 4 KiB block holds the seed and its own number, so data at a wrong address is recognised.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define BLOCKS 25600u /* 100 MiB, the size of recovery_b */
#define THREADS 4u
#define SHARE (BLOCKS / THREADS)
#define UNIT 256u

static char node[128];
static uint64_t seed;

static void fill(uint64_t *p, uint64_t block)
{
	uint64_t x = (seed + 1) * 0x9e3779b97f4a7c15ull ^ (block + 1) * 0xbf58476d1ce4e5b9ull;
	int i;

	p[0] = 0x6b61727961627566ull;
	p[1] = seed;
	p[2] = block;
	for (i = 3; i < 512; i++) {
		x ^= x << 13;
		x ^= x >> 7;
		x ^= x << 17;
		p[i] = x;
	}
}

static int open_part(const char *label, int flags)
{
	char path[128], line[256], found[64] = "";
	unsigned long long size = 0;
	struct stat st;
	FILE *f;
	int fd;

	snprintf(node, sizeof(node), "/dev/block/by-name/%s", label);
	fd = open(node, flags | O_CLOEXEC);
	if (fd < 0 || fstat(fd, &st) || !S_ISBLK(st.st_mode)) {
		printf("STOP: %s: %s\n", node, strerror(errno));
		exit(2);
	}
	snprintf(path, sizeof(path), "/sys/dev/block/%u:%u/uevent", major(st.st_rdev), minor(st.st_rdev));
	f = fopen(path, "r");
	while (f && fgets(line, sizeof(line), f))
		sscanf(line, "PARTNAME=%63s", found);
	if (f)
		fclose(f);
	if (strcmp(found, label) || ioctl(fd, BLKGETSIZE64, &size) ||
	    (!strcmp(label, "recovery_b") && size != BLOCKS * 4096ull)) {
		printf("STOP: %s is \"%s\", %llu bytes\n", node, found, size);
		exit(2);
	}
	return fd;
}

static uint64_t *pages(unsigned int n)
{
	void *p;

	if (posix_memalign(&p, 4096, n * 4096ul))
		exit(2);
	return p;
}

static void *writer(void *arg)
{
	static const unsigned int sizes[] = { 1, 4, 16, 64, 256, 2, 128, 8 };
	unsigned int id = (uintptr_t)arg, units = SHARE / UNIT, u, k, done, n, i;
	int fd = open_part("recovery_b", O_RDWR | (id == 3 ? 0 : O_DIRECT));
	uint64_t *buf = pages(UNIT);

	for (u = 0; u < units; u++) {
		/* Forwards, backwards, and two jumping orders (7 and 11 have no factor in common with 25). */
		k = id == 0 ? u : id == 1 ? units - 1 - u : u * (id == 2 ? 7 : 11) % units;
		for (done = 0; done < UNIT; done += n) {
			uint64_t first = id * (uint64_t)SHARE + k * UNIT + done;

			n = sizes[(u + id) % 8];
			for (i = 0; i < n; i++)
				fill(buf + i * 512, first + i);
			if (pwrite(fd, buf, n * 4096ul, first * 4096) != (ssize_t)(n * 4096ul)) {
				printf("write failed at block %llu: %s\n", (unsigned long long)first, strerror(errno));
				return (void *)1;
			}
		}
	}
	if (fsync(fd)) {
		printf("fsync: %s\n", strerror(errno));
		return (void *)1;
	}
	close(fd);
	return NULL;
}

static int verify(void)
{
	uint64_t *got = pages(128), *want = pages(1), block;
	int fd = open_part("recovery_b", O_RDONLY | O_DIRECT), bad = 0;
	unsigned int i;

	for (block = 0; block < BLOCKS; block += 128) {
		if (pread(fd, got, 128 * 4096, block * 4096) != 128 * 4096) {
			printf("read failed at block %llu: %s\n", (unsigned long long)block, strerror(errno));
			return 1;
		}
		for (i = 0; i < 128; i++) {
			fill(want, block + i);
			if (!memcmp(want, got + i * 512, 4096))
				continue;
			if (bad++ < 5)
				printf("block %llu holds seed %llu block %llu\n", (unsigned long long)block + i,
				       (unsigned long long)got[i * 512 + 1], (unsigned long long)got[i * 512 + 2]);
		}
	}
	printf("verify %llu: %d of %u blocks wrong\n", (unsigned long long)seed, bad, BLOCKS);
	return bad != 0;
}

int main(int argc, char **argv)
{
	pthread_t t[THREADS];
	void *result;
	uintptr_t i;
	int bad = 0;

	setvbuf(stdout, NULL, _IOLBF, 0);
	if (argc != 3)
		return printf("usage: write-check write|verify SEED, write-check same LABEL\n"), 2;
	if (!strcmp(argv[1], "same")) {
		int fd = open_part(argv[2], O_RDWR | O_DIRECT);
		uint64_t *buf = pages(1);

		if (pread(fd, buf, 4096, 1 << 20) != 4096)
			return printf("STOP: cannot read %s\n", argv[2]), 2;
		if (pwrite(fd, buf, 4096, 1 << 20) == 4096 && !fsync(fd))
			return printf("%s LET THROUGH\n", argv[2]), 1;
		return printf("%s refused (%s)\n", argv[2], strerror(errno)), 0;
	}
	seed = strtoull(argv[2], NULL, 10);
	if (!strcmp(argv[1], "write")) {
		for (i = 0; i < THREADS; i++)
			if (pthread_create(&t[i], NULL, writer, (void *)i))
				return 2;
		for (i = 0; i < THREADS; i++) {
			pthread_join(t[i], &result);
			bad |= result != NULL;
		}
		if (bad)
			return 1;
	} else if (strcmp(argv[1], "verify")) {
		return 2;
	}
	return verify();
}
