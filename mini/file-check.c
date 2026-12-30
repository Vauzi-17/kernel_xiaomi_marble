// SPDX-License-Identifier: GPL-2.0-only
/*
 * file-check write|verify DIR SEED BIG_MB SMALL
 *
 * Writes files whose content follows from SEED and their name alone, so that another kernel can
 * check them later without any notes:
 *   big      BIG_MB MiB through the page cache in mixed sizes, then every 37th block written again
 *   direct   BIG_MB/8 MiB with O_DIRECT, backwards, every 11th block written again
 *   mapped   4 MiB through a shared mapping
 *   log      2000 appended lines, fsync every 100
 *   s/N      SMALL files of 0 to 40000 bytes; every 5th is renamed to s/r_N, every 7th overwritten
 * verify also fails when a file is missing, has another size, or when there is one too many.
 * Exit 0: everything written, or everything equal.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define BLOCK 4096
#define MAPPED 1024
#define LINES 2000
#define LINE 64

static uint64_t seed;
static int bad;

static void fail(const char *what)
{
	printf("STOP: %s: %s\n", what, strerror(errno));
	exit(1);
}

static void fill(uint8_t *out, uint64_t file, uint64_t block, uint64_t version)
{
	uint64_t x = (seed + 1) * 0x9e3779b97f4a7c15ull ^ (file + 1) * 0xbf58476d1ce4e5b9ull ^
		     (block + 1) * 0x94d049bb133111ebull ^ (version + 1) * 0xd6e8feb86659fd93ull;
	uint64_t *p = (uint64_t *)out;
	int i;

	for (i = 0; i < BLOCK / 8; i++) {
		x ^= x << 13;
		x ^= x >> 7;
		x ^= x << 17;
		p[i] = x;
	}
}

static uint8_t *pages(unsigned int n)
{
	void *p;

	if (posix_memalign(&p, BLOCK, (size_t)n * BLOCK))
		fail("memory");
	return p;
}

static int make(const char *name, int flags)
{
	int fd = open(name, O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC | flags, 0600);

	if (fd < 0)
		fail(name);
	return fd;
}

static void put(int fd, const void *data, size_t size, off_t at, const char *name)
{
	if (pwrite(fd, data, size, at) != (ssize_t)size)
		fail(name);
}

static void done(int fd, const char *name)
{
	if (fsync(fd) || close(fd))
		fail(name);
}

static void write_big(uint64_t blocks)
{
	static const unsigned int sizes[] = { 1, 4, 16, 64, 256, 2, 128, 8 };
	uint8_t *buf = pages(256);
	uint64_t at, i, n;
	unsigned int turn = 0;
	int fd = make("big", 0);

	for (at = 0; at < blocks; at += n) {
		n = sizes[turn++ % 8];
		n = n < blocks - at ? n : blocks - at;
		for (i = 0; i < n; i++)
			fill(buf + i * BLOCK, 1, at + i, 0);
		put(fd, buf, n * BLOCK, at * BLOCK, "big");
	}
	if (fsync(fd))
		fail("big");
	for (at = 0; at < blocks; at += 37) {
		fill(buf, 1, at, 1);
		put(fd, buf, BLOCK, at * BLOCK, "big again");
	}
	done(fd, "big");
}

static void write_direct(uint64_t blocks)
{
	uint8_t *buf = pages(1);
	uint64_t at;
	int fd = make("direct", O_DIRECT);

	for (at = blocks; at--;) {
		fill(buf, 2, at, 0);
		put(fd, buf, BLOCK, at * BLOCK, "direct");
	}
	for (at = 0; at < blocks; at += 11) {
		fill(buf, 2, at, 1);
		put(fd, buf, BLOCK, at * BLOCK, "direct again");
	}
	done(fd, "direct");
}

static void write_mapped(void)
{
	int fd = make("mapped", 0), i;
	uint8_t *map;

	if (ftruncate(fd, MAPPED * BLOCK))
		fail("mapped");
	map = mmap(NULL, MAPPED * BLOCK, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (map == MAP_FAILED)
		fail("mapped");
	for (i = 0; i < MAPPED; i++)
		fill(map + i * BLOCK, 3, i, 0);
	if (msync(map, MAPPED * BLOCK, MS_SYNC) || munmap(map, MAPPED * BLOCK))
		fail("mapped");
	done(fd, "mapped");
}

static void line(char *out, int i)
{
	snprintf(out, LINE + 1, "%016llx line %08d %032d\n", (unsigned long long)seed, i, i * 7);
}

static void write_log(void)
{
	int fd = make("log", O_APPEND), i;
	char text[LINE + 1];

	for (i = 0; i < LINES; i++) {
		line(text, i);
		if (write(fd, text, LINE) != LINE || (i % 100 == 99 && fsync(fd)))
			fail("log");
	}
	done(fd, "log");
}

static size_t small_size(int i)
{
	return i % 50 ? (size_t)(i * 7919 % 40001) : 0;
}

static void small_data(uint8_t *buf, int i, int version)
{
	int k;

	for (k = 0; k < 10; k++)
		fill(buf + k * BLOCK, 1000 + i, k, version);
}

static void write_small(int count)
{
	uint8_t *buf = pages(10);
	char name[32], other[32];
	int i, fd;

	if (mkdir("s", 0700))
		fail("s");
	for (i = 0; i < count; i++) {
		snprintf(name, sizeof(name), "s/%d", i);
		small_data(buf, i, 0);
		fd = make(name, 0);
		put(fd, buf, small_size(i), 0, name);
		if (i % 7 == 0) {
			small_data(buf, i, 1);
			put(fd, buf, small_size(i), 0, name);
		}
		if (i % 20 == 0 && fsync(fd))
			fail(name);
		if (close(fd))
			fail(name);
		snprintf(other, sizeof(other), "s/r_%d", i);
		if (i % 5 == 0 && rename(name, other))
			fail(other);
	}
}

static int look(const char *name, off_t size)
{
	int fd = open(name, O_RDONLY | O_CLOEXEC);
	struct stat st;

	if (fd < 0 || fstat(fd, &st) || st.st_size != size) {
		printf("%s: %s\n", name, fd < 0 ? strerror(errno) : "another size");
		bad++;
		if (fd >= 0)
			close(fd);
		return -1;
	}
	return fd;
}

static void compare(const char *name, uint64_t file, uint64_t blocks, unsigned int again)
{
	uint8_t *got = pages(256), *want = pages(1);
	uint64_t at, i, n, wrong = 0;
	int fd = look(name, blocks * BLOCK);

	for (at = 0; fd >= 0 && at < blocks; at += n) {
		n = blocks - at < 256 ? blocks - at : 256;
		if (pread(fd, got, n * BLOCK, at * BLOCK) != (ssize_t)(n * BLOCK)) {
			printf("%s: read failed at block %llu: %s\n", name, (unsigned long long)at, strerror(errno));
			wrong++;
			break;
		}
		for (i = 0; i < n; i++) {
			fill(want, file, at + i, again && (at + i) % again == 0);
			if (memcmp(want, got + i * BLOCK, BLOCK) && wrong++ < 3)
				printf("%s: block %llu differs\n", name, (unsigned long long)(at + i));
		}
	}
	bad += wrong != 0;
	if (fd >= 0)
		close(fd);
}

static int entries(const char *path)
{
	DIR *dir = opendir(path);
	struct dirent *e;
	int n = 0;

	while (dir && (e = readdir(dir)))
		n += strcmp(e->d_name, ".") && strcmp(e->d_name, "..");
	if (dir)
		closedir(dir);
	return n;
}

static void verify(uint64_t blocks, int count)
{
	uint8_t *got = pages(10), *want = pages(10);
	char name[32], text[LINE + 1], have[LINE];
	int i, fd;

	compare("big", 1, blocks, 37);
	compare("direct", 2, blocks / 8, 11);
	compare("mapped", 3, MAPPED, 0);
	fd = look("log", LINES * LINE);
	for (i = 0; fd >= 0 && i < LINES; i++) {
		line(text, i);
		if (read(fd, have, LINE) != LINE || memcmp(text, have, LINE)) {
			printf("log: line %d differs\n", i);
			bad++;
			break;
		}
	}
	if (fd >= 0)
		close(fd);
	for (i = 0; i < count; i++) {
		size_t size = small_size(i);

		snprintf(name, sizeof(name), i % 5 ? "s/%d" : "s/r_%d", i);
		fd = look(name, size);
		if (fd < 0)
			continue;
		small_data(want, i, i % 7 == 0);
		if (pread(fd, got, size, 0) != (ssize_t)size || memcmp(got, want, size)) {
			printf("%s differs\n", name);
			bad++;
		}
		close(fd);
	}
	if (entries(".") != 5 || entries("s") != count) {
		printf("%d and %d entries instead of 5 and %d\n", entries("."), entries("s"), count);
		bad++;
	}
	printf("verify %llu: %d of %d files wrong\n", (unsigned long long)seed, bad, count + 4);
}

int main(int argc, char **argv)
{
	uint64_t blocks;
	int count;

	setvbuf(stdout, NULL, _IOLBF, 0);
	if (argc != 6 || (strcmp(argv[1], "write") && strcmp(argv[1], "verify")))
		return printf("usage: file-check write|verify DIR SEED BIG_MB SMALL\n"), 2;
	seed = strtoull(argv[3], NULL, 10);
	blocks = strtoull(argv[4], NULL, 10) * 256;
	count = atoi(argv[5]);
	if (!blocks || count < 1)
		return 2;
	umask(077);
	/* Never into a folder that is there already. */
	if (!strcmp(argv[1], "write") && mkdir(argv[2], 0700))
		fail(argv[2]);
	if (chdir(argv[2]))
		fail(argv[2]);
	if (!strcmp(argv[1], "verify")) {
		verify(blocks, count);
		return bad != 0;
	}
	write_big(blocks);
	write_direct(blocks / 8);
	write_mapped();
	write_log();
	write_small(count);
	sync();
	printf("written: %llu MiB, %d files\n", (unsigned long long)(blocks + blocks / 8) / 256 + 4, count + 4);
	return 0;
}
