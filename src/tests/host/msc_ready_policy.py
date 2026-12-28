#!/usr/bin/env python3
"""Host-only test of patched pkg_sync() and its new helper.
Usage: python3 test_policy.py /path/to/patched/WINUSB-root
Requires a C compiler (CC, default cc). No actual Windows/IOS/USB code runs.
"""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

src = (Path(sys.argv[1]) / "src/vxd/pnpusb.c").read_text()
start = src.index("static int msc_has_ios_unit(")
end = src.index("/* disks of a devnode", start)
policy = src[start:end]
harness = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned short u16;
typedef unsigned char u8;
enum { DK_USB=3, DK_NVME=2, UD_BOT=4, UD_UAS=5, UD_KBD=2,
       UN_DEV=2, UN_HC=1, WINF_USBTREE=0x0010, WINE_OK=0 };
struct blkdev { int kind, owner, present, cdrom; };
struct winusbnode { int type, driver; u16 id; };
struct pnode { int seen; };
struct winapireq { int fn; size_t buflen, retlen; };
static struct blkdev disks[8];
static struct winusbnode tree[8];
static struct pnode nodes[8];
static int ndisks, ntree, existing[8], created[8], fail_tree;
static struct pnode pnp_nodes[8];
static int pnp_nnodes;
static int blk_count(void) { return ndisks; }
static struct blkdev *blk_get(int i) { return &disks[i]; }
static void ps2_adopt(void) {}
static void sync_nvme(void) {}
static void *vmm_heap_alloc(size_t n) { return malloc(n); }
static void vmm_heap_free(void *p) { free(p); }
static int usb_api(struct winapireq *r, u8 *buf) {
    if (fail_tree) return -1;
    assert(r->buflen >= ntree*sizeof(*tree));
    memcpy(buf, tree, ntree*sizeof(*tree));
    r->retlen = ntree*sizeof(*tree);
    return WINE_OK;
}
static void sync_wdm(struct winusbnode *t, int n) { (void)t; (void)n; }
static struct pnode *pnp_node_by_usbid(u16 id) {
    return existing[id] ? &nodes[id] : NULL;
}
static void create_child(struct winusbnode *t, int n, struct winusbnode *d) {
    (void)t; (void)n; created[d->id]++; existing[d->id]=1;
}
'''
tests = r'''
int main(void) {
    tree[0]=(struct winusbnode){UN_DEV, UD_BOT, 1};
    tree[1]=(struct winusbnode){UN_DEV, UD_BOT, 2};
    tree[2]=(struct winusbnode){UN_DEV, UD_KBD, 3};
    tree[3]=(struct winusbnode){UN_DEV, UD_BOT, 4};
    tree[4]=(struct winusbnode){UN_DEV, UD_UAS, 5};
    tree[5]=(struct winusbnode){UN_HC, 0, 6};
    ntree=6;
    disks[0]=(struct blkdev){DK_USB, 2, 1, 0}; /* immediately ready */
    disks[1]=(struct blkdev){DK_NVME, 1, 1, 0}; /* unrelated */
    disks[2]=(struct blkdev){DK_USB, 4, 0, 1}; /* empty optical drive */
    disks[3]=(struct blkdev){DK_USB, 5, 0, 0}; /* absent UAS medium */
    ndisks=4;
    pkg_sync();
    assert(created[1]==0 && created[2]==1 && created[3]==1);
    assert(created[4]==1 && created[5]==0 && created[6]==0);
    puts("PASS: defer unready BOT/UAS, allow ready BOT, optical and keyboard; ignore unrelated disk");
    pkg_sync();
    assert(created[1]==0 && created[2]==1 && nodes[2].seen);
    puts("PASS: repeated scan: no duplicate nodes");
    disks[4]=(struct blkdev){DK_USB, 1, 1, 0}; ndisks++;
    disks[3].present=1;
    pkg_sync();
    assert(created[1]==1 && created[5]==1);
    puts("PASS: late media creates node on next scan (BOT and UAS)");
    disks[4].present=0; nodes[1].seen=0;
    pkg_sync();
    assert(created[1]==1 && nodes[1].seen);
    puts("PASS: already-enumerated device stays seen after medium loss");
    tree[0].type=UN_HC; nodes[1].seen=0;
    pkg_sync();
    assert(nodes[1].seen==0 && created[1]==1);
    puts("PASS: disconnected device not marked seen (normal removal policy)");
    fail_tree=1; pnp_nnodes=1;
    pkg_sync(); assert(pnp_nodes[0].seen);
    puts("PASS: failed tree query preserves existing nodes");
    return 0;
}
'''
with tempfile.TemporaryDirectory() as d:
    path = Path(d)
    c = path / "test.c"
    c.write_text(harness + policy + tests)
    subprocess.run(shlex.split(os.environ.get("CC", "cc")) + [
        "-std=c99", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(path/"test")], check=True)
    subprocess.run([str(path/"test")], check=True)
