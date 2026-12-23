/*
 * Copyright (C) 2026 AERA Recovery Project contributors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Runs the same Adreno EGL + gralloc sequence as AERA's GpuRenderer in a
 * throwaway process, so a driver crash or hang cannot take the recovery UI down
 * with it. Exit code 0 means a native buffer was allocated, imported as an
 * EGLImage, rendered to and read back correctly. Other codes name the step.
 */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

namespace {

// Minimal EGL/GLES/AHardwareBuffer ABI; everything is resolved at runtime.
struct BufferDesc {
  uint32_t width, height, layers, format;
  uint64_t usage;
  uint32_t stride, rfu0;
  uint64_t rfu1;
};
struct NativeHandle {
  int version, num_fds, num_ints;
};
constexpr uint32_t kRgba8888 = 1;
constexpr uint64_t kUsage = 3ULL         // CPU_READ_OFTEN
                            | 3ULL << 4  // CPU_WRITE_OFTEN
                            | 1ULL << 9  // GPU_FRAMEBUFFER
                            | 1ULL << 11;  // COMPOSER_OVERLAY

int Fail(int code, const char* step, const char* detail) {
  printf("E:aera-gpu-probe: %s failed: %s\n", step, detail ? detail : "?");
  fflush(stdout);
  return code;
}

template <typename T>
bool Load(void* library, const char* name, T* out) {
  *out = reinterpret_cast<T>(dlsym(library, name));
  return *out != nullptr;
}

}  // namespace

int main() {
  setvbuf(stdout, nullptr, _IOLBF, 0);
  void* egl = dlopen("/vendor/lib64/egl/libEGL_adreno.so", RTLD_NOW | RTLD_GLOBAL);
  if (!egl) return Fail(10, "loading EGL", dlerror());
  void* gles = dlopen("/vendor/lib64/egl/libGLESv2_adreno.so", RTLD_NOW | RTLD_GLOBAL);
  if (!gles) return Fail(11, "loading GLES", dlerror());
  void* window = dlopen("libnativewindow.so", RTLD_NOW | RTLD_GLOBAL);
  if (!window) return Fail(12, "loading libnativewindow", dlerror());

  void* (*get_display)(void*);
  unsigned (*initialize)(void*, int*, int*);
  unsigned (*bind_api)(unsigned);
  unsigned (*choose_config)(void*, const int*, void**, int, int*);
  void* (*create_pbuffer)(void*, void*, const int*);
  void* (*create_context)(void*, void*, void*, const int*);
  unsigned (*make_current)(void*, void*, void*, void*);
  int (*get_error)();
  void* (*get_proc)(const char*);
  if (!Load(egl, "eglGetDisplay", &get_display) ||
      !Load(egl, "eglInitialize", &initialize) ||
      !Load(egl, "eglBindAPI", &bind_api) ||
      !Load(egl, "eglChooseConfig", &choose_config) ||
      !Load(egl, "eglCreatePbufferSurface", &create_pbuffer) ||
      !Load(egl, "eglCreateContext", &create_context) ||
      !Load(egl, "eglMakeCurrent", &make_current) ||
      !Load(egl, "eglGetError", &get_error) ||
      !Load(egl, "eglGetProcAddress", &get_proc))
    return Fail(13, "EGL symbols", dlerror());

  char detail[32];
  void* display = get_display(nullptr);
  int major = 0, minor = 0;
  if (!display || !initialize(display, &major, &minor)) {
    snprintf(detail, sizeof(detail), "%#x", get_error());
    return Fail(20, "eglInitialize", detail);
  }
  printf("I:aera-gpu-probe: EGL %d.%d\n", major, minor);
  bind_api(0x30A0);  // EGL_OPENGL_ES_API

  const int config_attributes[] = {0x3033, 0x0001, 0x3040, 0x0004, 0x3024, 8,
                                   0x3023, 8,      0x3022, 8,      0x3021, 8,
                                   0x3038};
  const int surface_attributes[] = {0x3057, 1, 0x3056, 1, 0x3038};
  const int context_attributes[] = {0x3098, 2, 0x3038};
  void* config = nullptr;
  int count = 0;
  if (!choose_config(display, config_attributes, &config, 1, &count) || count != 1)
    return Fail(21, "eglChooseConfig", "no matching config");
  void* surface = create_pbuffer(display, config, surface_attributes);
  void* context = create_context(display, config, nullptr, context_attributes);
  if (!surface || !context || !make_current(display, surface, surface, context)) {
    snprintf(detail, sizeof(detail), "%#x", get_error());
    return Fail(22, "GLES context", detail);
  }

  const unsigned char* (*get_string)(unsigned);
  unsigned (*gl_error)();
  void (*gen_textures)(int, unsigned*);
  void (*bind_texture)(unsigned, unsigned);
  void (*gen_framebuffers)(int, unsigned*);
  void (*bind_framebuffer)(unsigned, unsigned);
  void (*framebuffer_texture)(unsigned, unsigned, unsigned, unsigned, int);
  unsigned (*check_framebuffer)(unsigned);
  void (*viewport)(int, int, int, int);
  void (*clear_color)(float, float, float, float);
  void (*clear)(unsigned);
  void (*finish)();
  void (*read_pixels)(int, int, int, int, unsigned, unsigned, void*);
  if (!Load(gles, "glGetString", &get_string) || !Load(gles, "glGetError", &gl_error) ||
      !Load(gles, "glGenTextures", &gen_textures) ||
      !Load(gles, "glBindTexture", &bind_texture) ||
      !Load(gles, "glGenFramebuffers", &gen_framebuffers) ||
      !Load(gles, "glBindFramebuffer", &bind_framebuffer) ||
      !Load(gles, "glFramebufferTexture2D", &framebuffer_texture) ||
      !Load(gles, "glCheckFramebufferStatus", &check_framebuffer) ||
      !Load(gles, "glViewport", &viewport) ||
      !Load(gles, "glClearColor", &clear_color) || !Load(gles, "glClear", &clear) ||
      !Load(gles, "glFinish", &finish) || !Load(gles, "glReadPixels", &read_pixels))
    return Fail(23, "GLES symbols", dlerror());
  printf("I:aera-gpu-probe: %s, %s\n",
         reinterpret_cast<const char*>(get_string(0x1F01)),
         reinterpret_cast<const char*>(get_string(0x1F02)));

  int (*allocate)(const BufferDesc*, void**);
  void (*describe)(const void*, BufferDesc*);
  const NativeHandle* (*native_handle)(const void*);
  void* (*to_window_buffer)(const void*);
  if (!Load(window, "AHardwareBuffer_allocate", &allocate) ||
      !Load(window, "AHardwareBuffer_describe", &describe) ||
      !Load(window, "AHardwareBuffer_getNativeHandle", &native_handle) ||
      !Load(window,
            "_ZN7android38AHardwareBuffer_to_ANativeWindowBufferEPK15AHardwareBuffer",
            &to_window_buffer))
    return Fail(30, "native buffer symbols", dlerror());

  BufferDesc request{};
  request.width = 1080;
  request.height = 2400;
  request.layers = 1;
  request.format = kRgba8888;
  request.usage = kUsage;
  void* buffer = nullptr;
  const int status = allocate(&request, &buffer);
  if (status != 0 || !buffer) {
    snprintf(detail, sizeof(detail), "status %d", status);
    return Fail(31, "native buffer allocation", detail);
  }
  BufferDesc actual{};
  describe(buffer, &actual);
  const NativeHandle* handle = native_handle(buffer);
  if (!handle || handle->num_fds < 1 || actual.stride == 0)
    return Fail(32, "native buffer handle", "no shareable plane");
  printf("I:aera-gpu-probe: buffer %ux%u stride %u\n", actual.width, actual.height,
         actual.stride);

  auto create_image = reinterpret_cast<void* (*)(void*, void*, unsigned, void*, const int*)>(
      get_proc("eglCreateImageKHR"));
  auto image_target = reinterpret_cast<void (*)(unsigned, void*)>(
      get_proc("glEGLImageTargetTexture2DOES"));
  if (!create_image || !image_target)
    return Fail(33, "EGLImage symbols", "extension missing");
  const int image_attributes[] = {0x30D2, 1, 0x3038};
  void* image = create_image(display, nullptr, 0x3140, to_window_buffer(buffer),
                             image_attributes);
  if (!image) {
    snprintf(detail, sizeof(detail), "%#x", get_error());
    return Fail(34, "EGLImage import", detail);
  }

  unsigned texture = 0, framebuffer = 0;
  gen_textures(1, &texture);
  bind_texture(0x0DE1, texture);
  image_target(0x0DE1, image);
  gen_framebuffers(1, &framebuffer);
  bind_framebuffer(0x8D40, framebuffer);
  framebuffer_texture(0x8D40, 0x8CE0, 0x0DE1, texture, 0);
  if (check_framebuffer(0x8D40) != 0x8CD5)
    return Fail(40, "framebuffer", "incomplete");
  viewport(0, 0, static_cast<int>(actual.width), static_cast<int>(actual.height));
  clear_color(1.0f, 0.0f, 1.0f, 1.0f);
  clear(0x4000);
  finish();
  unsigned char pixel[4] = {};
  read_pixels(540, 1200, 1, 1, 0x1908, 0x1401, pixel);
  const unsigned error = gl_error();
  const unsigned char expected[4] = {255, 0, 255, 255};
  if (error != 0 || memcmp(pixel, expected, sizeof(pixel)) != 0) {
    snprintf(detail, sizeof(detail), "gl %#x pixel %02x%02x%02x%02x", error, pixel[0],
             pixel[1], pixel[2], pixel[3]);
    return Fail(41, "render readback", detail);
  }
  printf("I:aera-gpu-probe: render test passed\n");
  fflush(stdout);
  // Skip driver teardown; the kernel releases everything with the process.
  _Exit(0);
}
