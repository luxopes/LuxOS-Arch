/* Decodes a video file in an endless loop into XRGB8888 pictures. */
#ifndef LUXOS_VIDEO_DECODER_H
#define LUXOS_VIDEO_DECODER_H

#include <stdbool.h>
#include <stdint.h>

struct decoder;

struct decoder *decoder_open(const char *path);
void decoder_close(struct decoder *d);

int decoder_width(const struct decoder *d);
int decoder_height(const struct decoder *d);

/* Time between two pictures returned by decoder_next(). */
int64_t decoder_frame_ns(const struct decoder *d);

/* Writes the next picture; after the last one it starts again. */
bool decoder_next(struct decoder *d, uint8_t *pixels, int stride);

#endif
