// SPDX-License-Identifier: GPL-2.0-only
/* cat-blocks PARTITION < LIST    copies the 4 KiB blocks "first count" of every line to stdout. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv)
{
	unsigned long long first, count, n;
	size_t size = 1 << 20;
	void *buf;
	int fd, got;

	if (argc != 2 || posix_memalign(&buf, 4096, size))
		return 2;
	fd = open(argv[1], O_RDONLY | O_DIRECT | O_CLOEXEC);
	if (fd < 0)
		return perror(argv[1]), 1;
	while ((got = scanf("%llu %llu", &first, &count)) == 2)
		for (; count; first += n, count -= n) {
			n = count < 256 ? count : 256;
			if (pread(fd, buf, n * 4096, first * 4096) != (ssize_t)(n * 4096) ||
			    fwrite(buf, 4096, n, stdout) != n)
				return perror("copy"), 1;
		}
	return got != EOF || fflush(stdout) ? 1 : 0;
}
