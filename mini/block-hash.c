// SPDX-License-Identifier: GPL-2.0-only
/*
 * block-hash PARTITION LIST OUT
 *
 * Writes one 64-bit value to OUT for every 4 KiB block that LIST names ("first count" per line), in
 * that order. Any single changed word changes the value. To find out whether anything wrote over old data.
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

#define THREADS 8
#define PIECE 256 /* blocks */

static struct range { uint64_t first, count, at; } *ranges;
static size_t used, next;
static uint64_t offset, total;
static uint64_t *out;
static int disk, failed;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static uint64_t value(const uint64_t *w)
{
	uint64_t h = 0x9e3779b97f4a7c15;

	for (int i = 0; i < 512; i++) {
		h = (h ^ w[i]) * 0xff51afd7ed558ccd;
		h ^= h >> 32;
	}
	return h;
}

static void *work(void *unused)
{
	uint64_t *buf, first, at, n;

	if (posix_memalign((void **)&buf, 4096, PIECE * 4096))
		return failed = 1, NULL;
	while (!failed) {
		pthread_mutex_lock(&lock);
		if (next == used) {
			pthread_mutex_unlock(&lock);
			break;
		}
		first = ranges[next].first + offset;
		at = ranges[next].at + offset;
		n = ranges[next].count - offset;
		if (n > PIECE)
			n = PIECE;
		offset += n;
		if (offset == ranges[next].count)
			next++, offset = 0;
		pthread_mutex_unlock(&lock);
		if (pread(disk, buf, n * 4096, first * 4096) != (ssize_t)(n * 4096)) {
			perror("read");
			failed = 1;
			break;
		}
		for (uint64_t i = 0; i < n; i++)
			out[at + i] = value(buf + i * 512);
	}
	free(buf);
	return unused;
}

int main(int argc, char **argv)
{
	pthread_t threads[THREADS];
	uint64_t first, count;
	size_t room = 0;
	FILE *f;
	int got;

	if (argc != 4 || !(f = fopen(argv[2], "r")))
		return printf("usage: block-hash PARTITION LIST OUT\n"), 2;
	while ((got = fscanf(f, "%lu %lu", &first, &count)) == 2) {
		if (used == room && !(ranges = realloc(ranges, (room = room * 2 + 1024) * sizeof(*ranges))))
			return 1;
		if (!count)
			return printf("empty range\n"), 1;
		ranges[used++] = (struct range){ first, count, total };
		total += count;
	}
	if (got != EOF || !used || !(out = malloc(total * 8)))
		return printf("bad list\n"), 1;
	fclose(f);
	disk = open(argv[1], O_RDONLY | O_DIRECT | O_CLOEXEC);
	if (disk < 0)
		return perror(argv[1]), 1;
	for (int i = 0; i < THREADS; i++)
		if (pthread_create(&threads[i], NULL, work, NULL))
			return 1;
	for (int i = 0; i < THREADS; i++)
		pthread_join(threads[i], NULL);
	if (failed || !(f = fopen(argv[3], "w")) || fwrite(out, 8, total, f) != total || fclose(f))
		return printf("failed\n"), 1;
	printf("%lu blocks\n", total);
	return 0;
}
