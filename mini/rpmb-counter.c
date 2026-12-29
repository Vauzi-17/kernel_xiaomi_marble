// SPDX-License-Identifier: GPL-2.0-only
/*
 * Print the write counter of the UFS secure storage (RPMB). It goes up with every write, so the
 * same number before and after a test proves that nothing was written.
 *
 * The only request this program can send is type 2, "read the write counter". It needs no key.
 * Do not run it while qseecomd is alive: the two would mix up each other's answers.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/bsg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#define NODE "/dev/0:0:0:49476"
#ifndef SG_IO
#define SG_IO 0x2285
#endif

static int command(int fd, const uint8_t *cdb, int len, uint8_t *data, int size, int in)
{
	uint8_t sense[96] = { 0 };
	struct sg_io_v4 io = {
		.guard = 'Q',
		.request_len = len, .request = (uintptr_t)cdb,
		.max_response_len = sizeof(sense), .response = (uintptr_t)sense,
		.timeout = 5000,
	};

	if (in) {
		io.din_xfer_len = size;
		io.din_xferp = (uintptr_t)data;
	} else {
		io.dout_xfer_len = size;
		io.dout_xferp = (uintptr_t)data;
	}
	if (ioctl(fd, SG_IO, &io) < 0) {
		printf("SG_IO %02x: %s\n", cdb[0], strerror(errno));
		return -1;
	}
	if (io.device_status || io.transport_status || io.driver_status) {
		printf("command %02x: device %x transport %x driver %x sense %02x/%02x/%02x\n", cdb[0],
		       io.device_status, io.transport_status, io.driver_status,
		       sense[2] & 15, sense[12], sense[13]);
		return -1;
	}
	return 0;
}

static int counter(int fd, const uint8_t *nonce)
{
	/* SECURITY PROTOCOL OUT and IN, protocol 0xec, RPMB region 0, 512 bytes */
	static const uint8_t out[12] = { 0xb5, 0xec, 0, 1, 0, 0, 0, 0, 2, 0 };
	static const uint8_t in[12] = { 0xa2, 0xec, 0, 1, 0, 0, 0, 0, 2, 0 };
	uint8_t frame[512] = { 0 };

	memcpy(frame + 484, nonce, 16);
	frame[511] = 2;
	if (command(fd, out, sizeof(out), frame, sizeof(frame), 0))
		return -1;
	memset(frame, 0, sizeof(frame));
	if (command(fd, in, sizeof(in), frame, sizeof(frame), 1))
		return -1;
	if (frame[510] != 2 || frame[511] != 0 || frame[508] || frame[509] ||
	    memcmp(frame + 484, nonce, 16)) {
		printf("bad answer: type %02x%02x result %02x%02x\n", frame[510], frame[511], frame[508],
		       frame[509]);
		return -1;
	}
	printf("counter %u\n", (unsigned)frame[500] << 24 | frame[501] << 16 | frame[502] << 8 | frame[503]);
	return 0;
}

int main(void)
{
	static const uint8_t request_sense[6] = { 0x03, 0, 0, 0, 18 };
	uint8_t nonce[16], sense[18];
	int fd = open(NODE, O_RDWR | O_CLOEXEC), rnd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);

	if (fd < 0 || read(rnd, nonce, sizeof(nonce)) != sizeof(nonce)) {
		printf("%s: %s\n", NODE, strerror(errno));
		return 1;
	}
	/* The first command after power on only reports the reset. */
	command(fd, request_sense, sizeof(request_sense), sense, sizeof(sense), 1);
	for (int i = 0; i < 3; i++)
		if (!counter(fd, nonce))
			return 0;
	return 1;
}
