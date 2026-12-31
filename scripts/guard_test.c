/* SPDX-License-Identifier: GPL-2.0-only */
/* Checks the rules of marble-guard on the computer that builds the kernel. Reads partition names. */
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "marble-guard-rules.h"

static int bad;
#define CHECK(x) do { if (!(x)) { printf("wrong: line %d: %s\n", __LINE__, #x); bad++; } } while (0)

int main(void)
{
	/* Every SCSI command that changes data, settings or the firmware. */
	static const unsigned char writes[] = {
		0x04, 0x0a, 0x15, 0x24, 0x2a, 0x2e, 0x2f, 0x3b, 0x3f, 0x41, 0x42, 0x48, 0x4c, 0x55, 0x5f,
		0x7f, 0x85, 0x89, 0x8a, 0x8b, 0x8e, 0x93, 0x94, 0x9a, 0x9c, 0xa1, 0xa4, 0xaa, 0xac, 0xae, 0xb5 };
	enum marble_guard_mode ro = MARBLE_GUARD_RO, data = MARBLE_GUARD_DATA, trial = MARBLE_GUARD_TRIAL,
		android = MARBLE_GUARD_ANDROID, keep = MARBLE_GUARD_KEEP, use = MARBLE_GUARD_USE;
	unsigned int i, f, o, allowed = 0, names = 0, open_ro = 0, open_data = 0, open_trial = 0,
		open_android = 0, open_keep = 0, open_use = 0;
	char name[80];

	for (i = 0; i < sizeof(writes); i++)
		CHECK(!marble_guard_scsi_ok(writes[i]));
	for (i = 0; i < 256; i++)
		allowed += marble_guard_scsi_ok(i);
	CHECK(allowed == 19);
	/* Every mode but "use" refuses to write to the RPMB, and no mode may set its key. */
	for (o = 0; o < 6; o++) {
		static const enum marble_guard_mode all[] = {
			MARBLE_GUARD_RO, MARBLE_GUARD_TRIAL, MARBLE_GUARD_DATA, MARBLE_GUARD_ANDROID,
			MARBLE_GUARD_KEEP, MARBLE_GUARD_USE };

		for (i = allowed = 0; i < 65536; i++)
			allowed += marble_guard_rpmb_ok(all[o], i);
		CHECK(allowed == (all[o] == use ? 4 : 3) && !marble_guard_rpmb_ok(all[o], 1));
		CHECK(marble_guard_rpmb_ok(all[o], 3) == (all[o] == use));
	}
	for (i = allowed = 0; i < 256; i++)
		for (f = 0; f < 256; f++)
			for (o = 0; o < 256; o++)
				allowed += marble_guard_query_ok(i, f, o);
	CHECK(allowed == 3 && !marble_guard_query_ok(0x16, 0x81, 0x3));

	CHECK(marble_guard_parse(NULL) == ro && marble_guard_parse("") == ro);
	CHECK(marble_guard_parse("ro") == ro && marble_guard_parse("off") == ro);
	CHECK(marble_guard_parse("DATA") == ro && marble_guard_parse("data ") == ro);
	CHECK(marble_guard_parse("data") == data && marble_guard_parse("trial") == trial);
	CHECK(marble_guard_parse("trial2") == ro && marble_guard_parse("tria") == ro);
	CHECK(!strcmp(marble_guard_mode_name(ro), "ro") && !strcmp(marble_guard_mode_name(data), "data"));
	CHECK(!strcmp(marble_guard_mode_name(trial), "trial"));
	CHECK(marble_guard_partition_ok(trial, "recovery_b") && marble_guard_partition_ok(trial, "oops"));
	CHECK(!marble_guard_partition_ok(trial, "userdata") && !marble_guard_partition_ok(trial, "recovery_a"));
	CHECK(!marble_guard_partition_ok(trial, NULL) && !marble_guard_partition_ok(trial, "metadata"));
	CHECK(!marble_guard_partition_ok(data, "recovery_b") && !marble_guard_partition_ok(ro, "recovery_b"));
	CHECK(!marble_guard_partition_ok(ro, NULL) && !marble_guard_partition_ok(data, NULL));
	CHECK(!marble_guard_partition_ok(data, "userdata2") && !marble_guard_partition_ok(data, "oop"));
	CHECK(marble_guard_partition_ok(ro, "oops") && marble_guard_partition_ok(data, "userdata"));
	CHECK(!marble_guard_partition_ok(ro, "userdata") && !marble_guard_partition_ok(data, "metadata"));
	CHECK(marble_guard_parse("android") == android && marble_guard_parse("Android") == ro);
	CHECK(marble_guard_parse("android ") == ro && !strcmp(marble_guard_mode_name(android), "android"));
	CHECK(!marble_guard_partition_ok(android, NULL) && !marble_guard_partition_ok(android, "metadata2"));
	CHECK(!marble_guard_partition_ok(android, "frp") && !marble_guard_partition_ok(android, "persist"));
	CHECK(marble_guard_parse("keep") == keep && marble_guard_parse("keep ") == ro);
	CHECK(marble_guard_parse("Keep") == ro && !strcmp(marble_guard_mode_name(keep), "keep"));
	CHECK(!marble_guard_partition_ok(keep, NULL) && !marble_guard_partition_ok(keep, "modemst"));
	/* What must stay closed even then: the lock of the phone, the keys and everything that starts it. */
	CHECK(!marble_guard_partition_ok(keep, "frp") && !marble_guard_partition_ok(keep, "keystore"));
	CHECK(!marble_guard_partition_ok(keep, "misc") && !marble_guard_partition_ok(keep, "super"));
	CHECK(marble_guard_parse("use") == use && marble_guard_parse("use ") == ro && marble_guard_parse("us") == ro);
	CHECK(!strcmp(marble_guard_mode_name(use), "use") && !marble_guard_partition_ok(use, NULL));
	CHECK(!marble_guard_partition_ok(use, "frp") && !marble_guard_partition_ok(use, "keystore"));
	CHECK(!marble_guard_partition_ok(use, "boot_b") && !marble_guard_partition_ok(use, "recovery_b"));
	CHECK(!marble_guard_partition_ok(use, "vbmeta_a") && !marble_guard_partition_ok(use, "super"));
	/* REQ_OP_WRITE is 1. Discard 3, secure erase 5, append 7, write zeroes 9 and the zone operations. */
	for (i = allowed = 0; i < 256; i++) {
		allowed += marble_guard_op_ok(android, i);
		CHECK(marble_guard_op_ok(keep, i) == marble_guard_op_ok(android, i));
		CHECK(marble_guard_op_ok(data, i) && marble_guard_op_ok(trial, i) &&
		      marble_guard_op_ok(use, i));
	}
	CHECK(allowed == 1 && marble_guard_op_ok(android, 1));
	while (scanf("%79s", name) == 1) {
		names++;
		CHECK(marble_guard_partition_ok(ro, name) == !strcmp(name, "oops"));
		CHECK(marble_guard_partition_ok(data, name) ==
		      (!strcmp(name, "oops") || !strcmp(name, "userdata")));
		CHECK(marble_guard_partition_ok(trial, name) ==
		      (!strcmp(name, "oops") || !strcmp(name, "recovery_b")));
		CHECK(marble_guard_partition_ok(android, name) ==
		      (!strcmp(name, "oops") || !strcmp(name, "userdata") || !strcmp(name, "metadata")));
		CHECK(marble_guard_partition_ok(keep, name) ==
		      (marble_guard_partition_ok(android, name) || !strcmp(name, "persist") ||
		       !strcmp(name, "modemst1") || !strcmp(name, "modemst2") || !strcmp(name, "fsg") ||
		       !strcmp(name, "fsc")));
		CHECK(marble_guard_partition_ok(use, name) ==
		      (marble_guard_partition_ok(keep, name) || !strcmp(name, "misc") ||
		       !strcmp(name, "rescue") || !strcmp(name, "boot_a") || !strcmp(name, "vendor_boot_a") ||
		       !strcmp(name, "dtbo_a") || !strcmp(name, "recovery_a")));
		open_use += marble_guard_partition_ok(use, name);
		open_keep += marble_guard_partition_ok(keep, name);
		open_android += marble_guard_partition_ok(android, name);
		open_trial += marble_guard_partition_ok(trial, name);
		open_ro += marble_guard_partition_ok(ro, name);
		open_data += marble_guard_partition_ok(data, name);
	}
	CHECK(!names || (open_ro == 1 && open_data == 2 && open_trial == 2 && open_android == 3 && open_keep == 8 &&
			 open_use == 14));
	printf("guard rules: %d wrong, %u partition names, %u, %u, %u, %u, %u and %u writable\n", bad, names, open_ro,
	       open_trial, open_data, open_android, open_keep, open_use);
	return bad != 0;
}
