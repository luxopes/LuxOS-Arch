# libluxos-video: animated wallpaper of luxos-backdrop (see luxos-video.h)
#   make OUT=directory      library $(OUT)/libluxos-video.so.0
OUT ?= .
GEN := $(OUT)/video-gen
PKGS := wayland-client libavformat libavcodec libavutil libswscale
CFLAGS ?= -O2 -g
override CFLAGS += -std=c11 -Wall -Wextra -fPIC -fvisibility=hidden -pthread $(shell pkg-config --cflags $(PKGS)) -I$(GEN) -I.
LDLIBS := $(shell pkg-config --libs $(PKGS))

$(OUT)/libluxos-video.so.0: decoder.c player.c decoder.h luxos-video.h $(GEN)/viewporter.c $(GEN)/viewporter.h
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,libluxos-video.so.0 -Wl,--no-undefined -o $@ \
		decoder.c player.c $(GEN)/viewporter.c $(LDLIBS)

$(GEN)/viewporter.h: ../luxos-wl/protocol/viewporter.xml
	@mkdir -p $(GEN)
	wayland-scanner client-header $< $@

$(GEN)/viewporter.c: ../luxos-wl/protocol/viewporter.xml
	@mkdir -p $(GEN)
	wayland-scanner private-code $< $@

.PHONY: clean
clean:
	rm -rf $(GEN) $(OUT)/libluxos-video.so.0
