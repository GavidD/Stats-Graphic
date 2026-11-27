/* Stand-in for libndi so the NDI sender can be tested without the real runtime.
   Mirrors NDIlib_send_create_t / NDIlib_video_frame_v2_t from the NDI SDK headers and logs what it receives.
   Build:  gcc -shared -fPIC -o tests/fakendi/libndi.so tests/fakendi/fake.c
   Run:    FAKE_LOG=/tmp/ndi.log NDI_LIB=$PWD/tests/fakendi/libndi.so python3 stat_graphics.py   (Linux)  */
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { const char* p_ndi_name; const char* p_groups; bool clock_video; bool clock_audio; } NDIlib_send_create_t;
typedef struct { int xres, yres; int FourCC; int frame_rate_N, frame_rate_D; float picture_aspect_ratio; int frame_format_type; int64_t timecode; uint8_t* p_data; union { int line_stride_in_bytes; int data_size_in_bytes; }; const char* p_metadata; int64_t timestamp; } NDIlib_video_frame_v2_t;
static FILE* lg;
bool NDIlib_initialize(void){ lg=fopen(getenv("FAKE_LOG"),"a"); fprintf(lg,"init sizeof_frame=%zu\n",sizeof(NDIlib_video_frame_v2_t)); fflush(lg); return true; }
void NDIlib_destroy(void){ fprintf(lg,"destroy_lib\n"); fflush(lg);}
void* NDIlib_send_create(const NDIlib_send_create_t* c){ fprintf(lg,"create '%s' clock_video=%d\n",c->p_ndi_name,c->clock_video); fflush(lg); return strdup(c->p_ndi_name);}
void NDIlib_send_destroy(void* h){ fprintf(lg,"destroy '%s'\n",(char*)h); fflush(lg); free(h);}
int NDIlib_send_get_no_connections(void* h, uint32_t t){ return 1; }
static int n=0;
void NDIlib_send_send_video_v2(void* h,const NDIlib_video_frame_v2_t* f){
  if(n++%10==0){ fprintf(lg,"frame '%s' %dx%d fourcc=%08x fps=%d/%d ar=%.3f fmt=%d stride=%d px0=%02x%02x%02x%02x\n",(char*)h,f->xres,f->yres,f->FourCC,f->frame_rate_N,f->frame_rate_D,f->picture_aspect_ratio,f->frame_format_type,f->line_stride_in_bytes,f->p_data[0],f->p_data[1],f->p_data[2],f->p_data[3]); fflush(lg);} }
