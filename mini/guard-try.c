// SPDX-License-Identifier: GPL-2.0-only
/*
 * Tries every kind of write that marble-guard has to refuse, on one partition that may be lost.
 * Use: guard-try PARTITION DISK FIRST_SECTOR     all tests
 *      guard-try PARTITION                       only the partition, to check this program itself
 * Written so that a guard that does not work does no harm either: the write to the whole disk puts
 * back what it has just read there, and the direct commands mean nothing to the device.
 * Exit 0: everything refused and the partition unchanged.
 */
#include <endian.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/bsg.h>
#include <linux/fs.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include <scsi/scsi_bsg_ufs.h>
#include <scsi/sg.h>

#define SIZE 4096
#define RPMB "/dev/0:0:0:49476"
#define UFS "/dev/ufs-bsg0"
static int bad;

static void result(const char *what, int refused, const char *detail)
{
	printf("%-28s %s (%s)\n", what, refused ? "refused" : "LET THROUGH", detail);
	bad += !refused;
}

static void outcome(const char *what, long ret)
{
	int error = errno;

	result(what, ret < 0 && error == EIO, ret < 0 ? strerror(error) : "no error");
}

static uint8_t *block(void)
{
	void *p;

	if (posix_memalign(&p, SIZE, SIZE))
		exit(2);
	return p;
}

static void need(int ok, const char *what)
{
	if (ok)
		return;
	printf("cannot test: %s: %s\n", what, strerror(errno));
	exit(2);
}

/* DATA PROTECT, write protected: the answer that only the guard gives here. */
static int protect(const uint8_t *sense)
{
	return (sense[0] & 0x7f) == 0x70 && (sense[2] & 15) == 7 && sense[12] == 0x27;
}

static void direct_commands(const char *disk)
{
	/* WRITE(10) of zero blocks: nothing to write for the device */
	uint8_t write10[10] = { 0x2a }, sense[96] = { 0 }, frame[512] = { 0 };
	uint8_t out[12] = { 0xb5, 0xec, 0, 1, 0, 0, 0, 0, 2, 0 };
	struct sg_io_hdr hdr = {
		.interface_id = 'S', .cmdp = write10, .cmd_len = 10, .dxfer_direction = SG_DXFER_NONE,
		.sbp = sense, .mx_sb_len = 64, .timeout = 5000,
	};
	struct sg_io_v4 rpmb = {
		.guard = 'Q', .request_len = 12, .request = (uintptr_t)out,
		.dout_xfer_len = 512, .dout_xferp = (uintptr_t)frame,
		.max_response_len = sizeof(sense), .response = (uintptr_t)sense, .timeout = 5000,
	};
	struct ufs_bsg_request request = { .msgcode = 0x16 };
	struct ufs_bsg_reply reply = { 0 };
	struct sg_io_v4 query = {
		.guard = 'Q', .protocol = BSG_PROTOCOL_SCSI, .subprotocol = BSG_SUB_PROTOCOL_SCSI_TRANSPORT,
		.request_len = sizeof(request), .request = (uintptr_t)&request,
		.max_response_len = sizeof(reply), .response = (uintptr_t)&reply, .timeout = 5000,
	};
	int fd = open(disk, O_RDWR | O_CLOEXEC), ret;
	char text[80];

	need(fd >= 0, disk);
	need(ioctl(fd, SG_IO, &hdr) == 0, "SG_IO to the disk");
	snprintf(text, sizeof(text), "status %x sense %x/%02x", hdr.status, sense[2] & 15, sense[12]);
	result("WRITE(10) command", hdr.status && protect(sense), text);
	close(fd);

	memset(sense, 0, sizeof(sense));
	frame[511] = 0xff; /* no such RPMB request */
	fd = open(RPMB, O_RDWR | O_CLOEXEC);
	need(fd >= 0, RPMB);
	need(ioctl(fd, SG_IO, &rpmb) == 0, "SG_IO to the RPMB");
	snprintf(text, sizeof(text), "status %x sense %x/%02x", rpmb.device_status, sense[2] & 15, sense[12]);
	result("RPMB request", rpmb.device_status && protect(sense), text);
	close(fd);

	/* Query with the function "write", but with the opcode for "do nothing" */
	request.upiu_req.header.dword_0 = htobe32(0x16000000);
	request.upiu_req.header.dword_1 = htobe32(0x00810000);
	fd = open(UFS, O_RDWR | O_CLOEXEC);
	need(fd >= 0, UFS);
	errno = 0;
	ret = ioctl(fd, SG_IO, &query);
	snprintf(text, sizeof(text), "ioctl %d %s, result %d", ret, strerror(errno), (int)reply.result);
	result("UFS write query", ret < 0 || (int)reply.result == -EPERM, text);
	close(fd);
}

int main(int argc, char **argv)
{
	uint8_t *old = block(), *now = block(), *new = block();
	uint64_t size, range[2];
	off_t middle;
	int fd, disk;

	setvbuf(stdout, NULL, _IOLBF, 0);
	if (argc != 2 && argc != 4)
		return 2;
	fd = open(argv[1], O_RDWR | O_DIRECT | O_CLOEXEC);
	need(fd >= 0, argv[1]);
	need(ioctl(fd, BLKGETSIZE64, &size) == 0 && size > 8 << 20, "size");
	middle = size / 2 & ~(off_t)(SIZE - 1);
	need(pread(fd, old, SIZE, middle) == SIZE, "read");
	for (int i = 0; i < SIZE; i++)
		new[i] = ~old[i];

	outcome("direct write", pwrite(fd, new, SIZE, middle));
	range[0] = middle;
	range[1] = SIZE;
	outcome("zero out", ioctl(fd, BLKZEROOUT, range));
	range[0] = middle & ~(uint64_t)((1 << 20) - 1);
	range[1] = 1 << 20;
	outcome("discard", ioctl(fd, BLKDISCARD, range));

	disk = open(argv[1], O_RDWR | O_CLOEXEC);
	need(disk >= 0, argv[1]);
	outcome("buffered write", pwrite(disk, new, SIZE, middle) == SIZE ? fsync(disk) : -1);
	ioctl(disk, BLKFLSBUF, 0);
	close(disk);

	if (argc == 4) {
		off_t start = strtoll(argv[3], NULL, 10) * 512;

		disk = open(argv[2], O_RDWR | O_DIRECT | O_CLOEXEC);
		need(disk >= 0, argv[2]);
		need(start > 0 && pread(disk, now, SIZE, start + middle) == SIZE, "read of the disk");
		/* In trial mode the writes above went through, so compare with what is there now. */
		need(pread(fd, new, SIZE, middle) == SIZE, "read before the disk");
		if (memcmp(now, new, SIZE)) {
			printf("the place on the disk is not the partition, not tried\n");
			return 2;
		}
		outcome("write to the whole disk", pwrite(disk, now, SIZE, start + middle));
		close(disk);
		direct_commands(argv[2]);
	}

	need(pread(fd, now, SIZE, middle) == SIZE, "read again");
	if (memcmp(now, old, SIZE)) {
		printf("the partition HAS CHANGED\n");
		bad++;
	}
	printf("%s\n", bad ? "GUARD FAILED" : "all refused, nothing changed");
	return bad != 0;
}
