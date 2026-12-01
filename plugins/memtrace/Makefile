CFLAGS ?= -O2
GLIB_CFLAGS := $(shell pkg-config --cflags glib-2.0)

memtrace.so: memtrace.c qemu-plugin.h qemu-plugin.h.checked
	$(CC) -std=c11 -Wall -Wextra -Wno-unused-parameter -Werror -fPIC -shared $(CFLAGS) $(GLIB_CFLAGS) \
		-o $@ memtrace.c

# The header must be the QEMU v6.2.0 include/qemu/qemu-plugin.h (FACT-QEMU).
qemu-plugin.h.checked: qemu-plugin.h qemu-plugin.h.sha256
	sha256sum -c qemu-plugin.h.sha256
	touch $@

clean:
	rm -f memtrace.so qemu-plugin.h.checked

.PHONY: clean
