// SPDX-License-Identifier: GPL-2.0-only
/*
 * Puts saved blocks of a partition back: map-restore LABEL|/dev/block/{zram,loop}N FILE BLOCKS|LIST
 *
 * With BLOCKS, FILE is the saved map of an f2fs partition, or the whole metadata partition, and goes
 * to the start. With LIST, the name of a file with "first count" per line, FILE holds those blocks.
 * Everything is read back. Refuses if the size does not match, if the partition does not have the
 * label, is mounted or in use, or if FILE holds a plain f2fs superblock although the partition is a
 * real one: there the map is encrypted.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define PIECE (4 << 20)

static void stop(const char *what)
{
	printf("STOP: %s: %s\n", what, errno ? strerror(errno) : "refused");
	exit(1);
}

/* The blocks of LIST. First all are checked, then written, then read back. */
static void put_list(int file, int disk, const char *name, unsigned long long file_size, unsigned long long size)
{
	unsigned long long first, count, at, n;
	unsigned char *want, *got;

	if (posix_memalign((void **)&want, 4096, PIECE) || posix_memalign((void **)&got, 4096, PIECE))
		stop("memory");
	for (int step = 0; step < 3; step++) {
		FILE *list = fopen(name, "r");
		int fields;

		if (!list)
			stop(name);
		at = 0;
		while ((fields = fscanf(list, "%llu %llu", &first, &count)) == 2) {
			errno = 0;
			if (!count || count > size / 4096 || first > size / 4096 - count)
				stop("range outside the partition");
			for (; count; first += n, count -= n, at += n * 4096) {
				n = count < PIECE / 4096 ? count : PIECE / 4096;
				if (!step)
					continue;
				if (pread(file, want, n * 4096, at) != (ssize_t)(n * 4096))
					stop("read file");
				if (step == 1 && pwrite(disk, want, n * 4096, first * 4096) != (ssize_t)(n * 4096))
					stop("write");
				if (step == 2 && pread(disk, got, n * 4096, first * 4096) != (ssize_t)(n * 4096))
					stop("read back");
				errno = 0;
				if (step == 2 && memcmp(want, got, n * 4096))
					stop("the partition reads back differently");
			}
		}
		fclose(list);
		errno = 0;
		if (fields != EOF || !at || at != file_size)
			stop("list and file do not match");
		if (step == 1 && (fsync(disk) || ioctl(disk, BLKFLSBUF, 0)))
			stop("flush");
	}
	printf("restored %llu listed blocks, read back equal\n", at / 4096);
}

int main(int argc, char **argv)
{
	char node[256], path[300], line[256], label[64] = "";
	unsigned long long size = 0, done, blocks, file_size;
	unsigned char *want, *got;
	struct dirent *entry;
	struct stat st;
	int file, disk, test, whole, listed;
	FILE *info;
	DIR *dir;

	if (argc != 4)
		return printf("usage: map-restore LABEL|/dev/block/zramN FILE BLOCKS|LIST\n"), 2;
	/* A stand-in in memory for rehearsals. */
	test = !strncmp(argv[1], "/dev/block/zram", 15) || !strncmp(argv[1], "/dev/block/loop", 15);
	snprintf(node, sizeof(node), test ? "%s" : "/dev/block/by-name/%s", argv[1]);
	whole = !strcmp(argv[1], "metadata");
	listed = argv[3][0] < '0' || argv[3][0] > '9';
	if (whole && listed)
		stop("metadata goes back as a whole");
	blocks = listed ? 0 : strtoull(argv[3], NULL, 10);
	file = open(argv[2], O_RDONLY | O_CLOEXEC);
	if (file < 0 || fstat(file, &st))
		stop(argv[2]);
	file_size = st.st_size;
	errno = 0;
	if (!listed && (!blocks || blocks % 512 || file_size != blocks * 4096))
		stop("size of the file");
	/* O_EXCL fails while anything has the partition mounted or mapped. */
	disk = open(node, O_RDWR | O_EXCL | O_DIRECT | O_CLOEXEC);
	if (disk < 0 || fstat(disk, &st))
		stop(node);
	if (!S_ISBLK(st.st_mode) || ioctl(disk, BLKGETSIZE64, &size))
		stop("not a disk");
	errno = 0;
	if (whole ? size != blocks * 4096 : size <= blocks * 4096)
		stop("size of the partition");
	snprintf(path, sizeof(path), "/sys/dev/block/%u:%u/uevent", major(st.st_rdev), minor(st.st_rdev));
	info = fopen(path, "r");
	if (!info)
		stop(path);
	while (fgets(line, sizeof(line), info))
		sscanf(line, "PARTNAME=%63s", label);
	fclose(info);
	errno = 0;
	if (!test && strcmp(label, argv[1]))
		stop("label of the partition");
	snprintf(path, sizeof(path), "/sys/dev/block/%u:%u/holders", major(st.st_rdev), minor(st.st_rdev));
	dir = opendir(path);
	while (dir && (entry = readdir(dir)))
		if (entry->d_name[0] != '.')
			stop("partition is mapped");
	errno = 0;
	if (listed) {
		put_list(file, disk, argv[3], file_size, size);
		return 0;
	}
	if (posix_memalign((void **)&want, 4096, PIECE) || posix_memalign((void **)&got, 4096, PIECE))
		stop("memory");
	if (pread(file, want, 4096, 0) != 4096)
		stop("read file");
	if (!test && !memcmp(want + 1024, "\x10\x20\xf5\xf2", 4))
		stop("this map is not encrypted");
	if (whole && memcmp(want + 1024 + 56, "\x53\xef", 2))
		stop("this is not the ext4 of metadata");
	/* The superblocks and checkpoints last, so that an interrupted run is not taken for a good one. */
	for (done = blocks * 4096; done;) {
		unsigned long long at = done > PIECE ? (done - 1) / PIECE * PIECE : 0;
		size_t n = done - at;

		if (pread(file, want, n, at) != (ssize_t)n)
			stop("read file");
		if (pwrite(disk, want, n, at) != (ssize_t)n)
			stop("write");
		done = at;
	}
	if (fsync(disk) || ioctl(disk, BLKFLSBUF, 0))
		stop("flush");
	for (done = 0; done < blocks * 4096; done += PIECE) {
		size_t n = blocks * 4096 - done < PIECE ? blocks * 4096 - done : PIECE;

		if (pread(file, want, n, done) != (ssize_t)n || pread(disk, got, n, done) != (ssize_t)n)
			stop("read back");
		errno = 0;
		if (memcmp(want, got, n))
			stop("the partition reads back differently");
	}
	printf("restored %llu blocks to %s, read back equal\n", blocks, node);
	return 0;
}
