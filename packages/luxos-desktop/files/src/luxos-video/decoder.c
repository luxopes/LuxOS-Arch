#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libswscale/swscale.h>
#include <stdlib.h>
#include "decoder.h"

/* Larger videos are scaled down and faster ones skip pictures, so that old computers keep up. */
#define MAX_WIDTH 1920
#define MAX_HEIGHT 1080
#define MAX_FPS 30.0
#define DEFAULT_FPS 24.0

struct decoder {
	AVFormatContext *format;
	AVCodecContext *codec;
	AVPacket *packet;
	AVFrame *frame;
	struct SwsContext *scaler;
	int scaler_width;
	int scaler_height;
	int scaler_format;
	int stream;
	int width;
	int height;
	int skip;
	int64_t frame_ns;
};

static bool
open_codec(struct decoder *d)
{
	const AVCodec *codec = NULL;
	d->stream = av_find_best_stream(d->format, AVMEDIA_TYPE_VIDEO, -1, -1, &codec, 0);
	if (d->stream < 0 || !codec) {
		return false;
	}
	d->codec = avcodec_alloc_context3(codec);
	if (!d->codec) {
		return false;
	}
	AVCodecParameters *parameters = d->format->streams[d->stream]->codecpar;
	if (avcodec_parameters_to_context(d->codec, parameters) < 0) {
		return false;
	}
	/* One thread keeps memory low; only a video above Full HD needs a second one. */
	d->codec->thread_count = parameters->height > MAX_HEIGHT ? 2 : 1;
	return avcodec_open2(d->codec, codec, NULL) == 0;
}

static bool
set_size(struct decoder *d)
{
	int width = d->codec->width;
	int height = d->codec->height;
	if (width < 2 || height < 2) {
		return false;
	}
	double scale = FFMIN(1.0, FFMIN((double)MAX_WIDTH / width, (double)MAX_HEIGHT / height));
	d->width = FFMAX(2, (int)(width * scale));
	d->height = FFMAX(2, (int)(height * scale));
	return true;
}

static void
set_speed(struct decoder *d)
{
	AVStream *stream = d->format->streams[d->stream];
	double fps = av_q2d(av_guess_frame_rate(d->format, stream, NULL));
	if (!(fps >= 1.0 && fps <= 1000.0)) {
		fps = DEFAULT_FPS;
	}
	d->skip = (int)(fps / (MAX_FPS + 1.0));
	d->frame_ns = (int64_t)(1e9 * (d->skip + 1) / fps);
}

struct decoder *
decoder_open(const char *path)
{
	struct decoder *d = calloc(1, sizeof *d);
	if (!d) {
		return NULL;
	}
	d->packet = av_packet_alloc();
	d->frame = av_frame_alloc();
	bool ok = d->packet && d->frame
		&& avformat_open_input(&d->format, path, NULL, NULL) == 0
		&& avformat_find_stream_info(d->format, NULL) >= 0
		&& open_codec(d)
		&& set_size(d);
	if (!ok) {
		decoder_close(d);
		return NULL;
	}
	set_speed(d);
	return d;
}

void
decoder_close(struct decoder *d)
{
	sws_freeContext(d->scaler);
	av_frame_free(&d->frame);
	av_packet_free(&d->packet);
	avcodec_free_context(&d->codec);
	avformat_close_input(&d->format);
	free(d);
}

int
decoder_width(const struct decoder *d)
{
	return d->width;
}

int
decoder_height(const struct decoder *d)
{
	return d->height;
}

int64_t
decoder_frame_ns(const struct decoder *d)
{
	return d->frame_ns;
}

static bool
rewind_video(struct decoder *d)
{
	avcodec_flush_buffers(d->codec);
	return av_seek_frame(d->format, d->stream, 0, AVSEEK_FLAG_BACKWARD) >= 0;
}

/* Gives the decoder one more packet. At the end of the file an empty packet flushes the last pictures. */
static bool
feed(struct decoder *d)
{
	int result = av_read_frame(d->format, d->packet);
	if (result < 0) {
		return avcodec_send_packet(d->codec, NULL) == 0;
	}
	if (d->packet->stream_index == d->stream) {
		/* a damaged packet is skipped */
		avcodec_send_packet(d->codec, d->packet);
	}
	av_packet_unref(d->packet);
	return true;
}

static bool
decode(struct decoder *d)
{
	bool rewound = false;
	for (;;) {
		int result = avcodec_receive_frame(d->codec, d->frame);
		if (result == 0) {
			return true;
		}
		if (result == AVERROR_EOF) {
			/* two ends in a row: the file has no picture at all */
			if (rewound || !rewind_video(d)) {
				return false;
			}
			rewound = true;
		} else if (result != AVERROR(EAGAIN)) {
			return false;
		}
		if (!feed(d)) {
			return false;
		}
	}
}

/* The "J" formats are old names for full range colours and libswscale warns about them. */
static enum AVPixelFormat
plain_format(int format)
{
	switch (format) {
	case AV_PIX_FMT_YUVJ420P: return AV_PIX_FMT_YUV420P;
	case AV_PIX_FMT_YUVJ422P: return AV_PIX_FMT_YUV422P;
	case AV_PIX_FMT_YUVJ444P: return AV_PIX_FMT_YUV444P;
	default: return format;
	}
}

/* Setting up the scaler is slow, so it happens only when the format of the pictures changes. */
static bool
prepare_scaler(struct decoder *d)
{
	AVFrame *f = d->frame;
	if (d->scaler && d->scaler_width == f->width && d->scaler_height == f->height && d->scaler_format == f->format) {
		return true;
	}
	sws_freeContext(d->scaler);
	d->scaler = sws_getContext(f->width, f->height, plain_format(f->format), d->width, d->height,
		AV_PIX_FMT_BGR0, SWS_BILINEAR, NULL, NULL, NULL);
	if (!d->scaler) {
		return false;
	}
	d->scaler_width = f->width;
	d->scaler_height = f->height;
	d->scaler_format = f->format;
	int colours = f->colorspace;
	if (colours == AVCOL_SPC_UNSPECIFIED) {
		colours = f->height >= 720 ? SWS_CS_ITU709 : SWS_CS_ITU601;
	}
	const int *matrix = sws_getCoefficients(colours);
	bool full_range = f->color_range == AVCOL_RANGE_JPEG || plain_format(f->format) != f->format;
	sws_setColorspaceDetails(d->scaler, matrix, full_range, matrix, 1, 0, 1 << 16, 1 << 16);
	return true;
}

static bool
convert(struct decoder *d, uint8_t *pixels, int stride)
{
	if (!prepare_scaler(d)) {
		return false;
	}
	uint8_t *planes[4] = { pixels };
	int strides[4] = { stride };
	return sws_scale(d->scaler, (const uint8_t *const *)d->frame->data, d->frame->linesize, 0,
		d->frame->height, planes, strides) > 0;
}

bool
decoder_next(struct decoder *d, uint8_t *pixels, int stride)
{
	for (int i = 0; i < d->skip; i++) {
		if (!decode(d)) {
			return false;
		}
	}
	return decode(d) && convert(d, pixels, stride);
}
