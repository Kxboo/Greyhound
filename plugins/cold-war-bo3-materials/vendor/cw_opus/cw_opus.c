/* cw_opus.dll (2026-12-08): Cold War sound data -> 16-bit PCM, OFFLINE, exactly as Greyhound's GameBlackOpsCW::ReadXSound decodes it:
   a run of { u32 block size, Opus packet } from data_offset; every packet decoded to 960 frames; every block writes 960 frames of the
   same reused PCM buffer (zeroed at the start), so the output is byte for byte Greyhound's export. Used by cwbo3/soundfiles.py so a map's
   sounds come from the game files without Cold War running. Built from Greyhound's own Opus (src/External/Opus, Release x64, static CRT):
       cl /O2 /MT /LD cw_opus.c /I <Opus>\include <Opus>\win32\VS2015\x64\Release\opus.lib /Fe:cw_opus.dll
   Opus is BSD licensed: COPYING beside this file. */
#include <stdint.h>
#include <string.h>
#include "opus.h"

__declspec(dllexport) int cw_opus_decode(const unsigned char *src, unsigned int size, unsigned int data_offset, unsigned int data_size,
                                         int rate, int channels, short *out, unsigned int out_frames_max)
{
    int err = 0;
    unsigned int consumed = 0, frames = 0;
    static short pcm[960 * 2 * 8];
    OpusDecoder *d;
    if (channels < 1 || channels > 8)
        return -10;
    d = opus_decoder_create(rate, channels, &err);
    if (err != OPUS_OK || d == NULL)
        return -1000 + err;
    memset(pcm, 0, sizeof(pcm));
    while (consumed < data_size)
    {
        uint32_t bs;
        int r;
        if ((uint64_t)data_offset + consumed + 4 > size)
            break;
        memcpy(&bs, src + data_offset + consumed, 4);
        consumed += 4;
        if ((uint64_t)data_offset + consumed + bs > size)
        {
            opus_decoder_destroy(d);
            return -2;
        }
        r = opus_decode(d, src + data_offset + consumed, (opus_int32)bs, pcm, 960, 0);
        if (r < 0)
        {
            opus_decoder_destroy(d);
            return -3;
        }
        if (frames + 960 > out_frames_max)
        {
            opus_decoder_destroy(d);
            return -4;
        }
        memcpy(out + (size_t)frames * channels, pcm, (size_t)960 * channels * sizeof(short));
        frames += 960;
        consumed += bs;
    }
    opus_decoder_destroy(d);
    return (int)frames;
}
