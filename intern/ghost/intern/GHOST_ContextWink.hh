/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup GHOST
 * OpenGL context on wink (Mesa's GL on the gex_wgpu WebGPU driver, linked
 * statically into the wasm module). wink is initialized in its
 * "GL on the main thread" mode: the WebGPU device, the canvas and the whole
 * driver live on the browser main thread, and any Blender pthread may make a
 * context current and call GL; calls are marshalled through Mesa's glthread
 * and calls that need an answer block the calling worker until main replies.
 * No JSPI is involved on Blender's side.
 *
 * Every context shares objects with the first one created, as GL contexts in
 * Blender always do (window, offscreen, render and shader-compile contexts).
 */

#pragma once

#include "GHOST_Context.hh"

#include <cstdint>

struct wink_context;
struct wink_surface;

class GHOST_ContextWink : public GHOST_Context {
 public:
  /**
   * \param canvas_selector: CSS selector of the canvas to present into, or
   * nullptr for an offscreen context (no default framebuffer).
   */
  GHOST_ContextWink(const GHOST_ContextParams &context_params,
                    const char *canvas_selector,
                    int32_t width,
                    int32_t height);
  ~GHOST_ContextWink() override;

  GHOST_TSuccess swapBufferAcquire() override
  {
    return GHOST_kSuccess;
  }
  GHOST_TSuccess swapBufferRelease() override;
  GHOST_TSuccess activateDrawingContext() override;
  GHOST_TSuccess releaseDrawingContext() override;
  GHOST_TSuccess initializeDrawingContext() override;
  GHOST_TSuccess releaseNativeHandles() override;
  GHOST_TSuccess setSwapInterval(int interval) override;
  GHOST_TSuccess getSwapInterval(int &interval_out) override;

  /** Resize the default framebuffer (and the canvas backing store). */
  void resize(int32_t width, int32_t height);

 private:
  const char *canvas_selector_;
  int32_t width_, height_;
  int swap_interval_ = 1;
  int swap_count_ = 0;
  wink_surface *surface_ = nullptr;
  wink_context *context_ = nullptr;
};
