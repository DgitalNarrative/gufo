// Empirical Strix Halo (gfx1151) hardware ceiling benchmark:
// 1. Cold-DRAM (256 MiB, 8x MALL) read-only & copy STREAM bandwidth
// 2. MALL-resident (16 MiB) read bandwidth
// 3. Peak FP16 WMMA (v_wmma_f32_16x16x16_f16) TFLOPS
// 4. Peak FP32 FMA (single-issue / dual-issue) TFLOPS
#include <hip/hip_runtime.h>

#include <cstdint>
#include <cstdio>
#include <vector>

typedef float float8 __attribute__((ext_vector_type(8)));
typedef uint32_t u32x8 __attribute__((ext_vector_type(8)));

__global__ void stream_read_kernel(const uint4* __restrict__ src,
                                   uint32_t* __restrict__ sink, size_t n_vec) {
  size_t idx = (size_t)blockIdx.x * blockDim.x + threadIdx.x;
  size_t stride = (size_t)gridDim.x * blockDim.x;
  uint32_t acc = 0;
  for (size_t i = idx; i < n_vec; i += stride) {
    uint4 v = src[i];
    acc ^= v.x ^ v.y ^ v.z ^ v.w;
  }
  if (acc == 0xdeadbeefu) sink[blockIdx.x] = acc;
}

__global__ void stream_copy_kernel(const uint4* __restrict__ src,
                                   uint4* __restrict__ dst, size_t n_vec) {
  size_t idx = (size_t)blockIdx.x * blockDim.x + threadIdx.x;
  size_t stride = (size_t)gridDim.x * blockDim.x;
  for (size_t i = idx; i < n_vec; i += stride) {
    dst[i] = src[i];
  }
}

__global__ __launch_bounds__(256) void wmma_peak_kernel(float* __restrict__ out,
                                                        int iters) {
  u32x8 a = {0x3c003c00u, 0x3c003c00u, 0x3c003c00u, 0x3c003c00u,
             0x3c003c00u, 0x3c003c00u, 0x3c003c00u, 0x3c003c00u};
  u32x8 b = {0x3c003c00u, 0x3c003c00u, 0x3c003c00u, 0x3c003c00u,
             0x3c003c00u, 0x3c003c00u, 0x3c003c00u, 0x3c003c00u};
  float8 c0 = {}, c1 = {}, c2 = {}, c3 = {};
  for (int i = 0; i < iters; ++i) {
    asm volatile("v_wmma_f32_16x16x16_f16 %0, %1, %2, %0"
                 : "+v"(c0)
                 : "v"(a), "v"(b));
    asm volatile("v_wmma_f32_16x16x16_f16 %0, %1, %2, %0"
                 : "+v"(c1)
                 : "v"(a), "v"(b));
    asm volatile("v_wmma_f32_16x16x16_f16 %0, %1, %2, %0"
                 : "+v"(c2)
                 : "v"(a), "v"(b));
    asm volatile("v_wmma_f32_16x16x16_f16 %0, %1, %2, %0"
                 : "+v"(c3)
                 : "v"(a), "v"(b));
  }
  if (threadIdx.x == 0 && blockIdx.x == 0)
    out[0] = c0[0] + c1[0] + c2[0] + c3[0];
}

__global__ __launch_bounds__(256) void fp32_peak_kernel(float* __restrict__ out,
                                                        int iters) {
  float a = 1.0001f, b = 0.9999f;
  float c0 = 0.1f, c1 = 0.2f, c2 = 0.3f, c3 = 0.4f;
  float c4 = 0.5f, c5 = 0.6f, c6 = 0.7f, c7 = 0.8f;
  for (int i = 0; i < iters; ++i) {
    c0 = __builtin_fmaf(a, b, c0);
    c1 = __builtin_fmaf(a, b, c1);
    c2 = __builtin_fmaf(a, b, c2);
    c3 = __builtin_fmaf(a, b, c3);
    c4 = __builtin_fmaf(a, b, c4);
    c5 = __builtin_fmaf(a, b, c5);
    c6 = __builtin_fmaf(a, b, c6);
    c7 = __builtin_fmaf(a, b, c7);
  }
  if (threadIdx.x == 0 && blockIdx.x == 0)
    out[0] = c0 + c1 + c2 + c3 + c4 + c5 + c6 + c7;
}

int main() {
  hipDeviceProp_t prop{};
  if (hipGetDeviceProperties(&prop, 0) != hipSuccess) {
    std::fprintf(stderr, "hipGetDeviceProperties failed\n");
    return 1;
  }
  std::printf("Device: %s (%s) CUs=%d clock=%d MHz warp=%d lds=%zu B\n",
              prop.name, prop.gcnArchName, prop.multiProcessorCount,
              prop.clockRate / 1000, prop.warpSize, prop.sharedMemPerBlock);

  hipEvent_t e0, e1;
  (void)hipEventCreate(&e0);
  (void)hipEventCreate(&e1);

  // 1. Cold DRAM Read (256 MiB) & Copy (128 MiB -> 128 MiB = 256 MiB traffic)
  const size_t bytes_read = 256ull << 20;
  const size_t bytes_copy = 128ull << 20;
  uint4* buf_a = nullptr;
  uint4* buf_b = nullptr;
  uint32_t* sink = nullptr;
  float* fout = nullptr;
  (void)hipMalloc(&buf_a, bytes_read);
  (void)hipMalloc(&buf_b, bytes_copy);
  (void)hipMalloc(&sink, 4096);
  (void)hipMalloc(&fout, 64);
  (void)hipMemset(buf_a, 0x5a, bytes_read);
  (void)hipMemset(buf_b, 0x3c, bytes_copy);
  (void)hipDeviceSynchronize();

  constexpr int kReps = 20;
  const int blocks = prop.multiProcessorCount * 32;
  // Warmup
  for (int r = 0; r < 5; ++r)
    stream_read_kernel<<<blocks, 256>>>(buf_a, sink, bytes_read / 16);
  (void)hipDeviceSynchronize();
  (void)hipEventRecord(e0);
  for (int r = 0; r < kReps; ++r)
    stream_read_kernel<<<blocks, 256>>>(buf_a, sink, bytes_read / 16);
  (void)hipEventRecord(e1);
  (void)hipEventSynchronize(e1);
  float ms = 0;
  (void)hipEventElapsedTime(&ms, e0, e1);
  double read_gbs = (double)bytes_read * kReps / (ms * 1e-3) / 1e9;
  std::printf("Cold DRAM Read  (256 MiB): %6.1f GB/s (%.1f%% of 256 GB/s)\n",
              read_gbs, 100.0 * read_gbs / 256.0);

  // Copy
  for (int r = 0; r < 5; ++r)
    stream_copy_kernel<<<blocks, 256>>>(buf_a, buf_b, bytes_copy / 16);
  (void)hipDeviceSynchronize();
  (void)hipEventRecord(e0);
  for (int r = 0; r < kReps; ++r)
    stream_copy_kernel<<<blocks, 256>>>(buf_a, buf_b, bytes_copy / 16);
  (void)hipEventRecord(e1);
  (void)hipEventSynchronize(e1);
  (void)hipEventElapsedTime(&ms, e0, e1);
  double copy_gbs = (double)(2 * bytes_copy) * kReps / (ms * 1e-3) / 1e9;
  std::printf("Cold DRAM Copy  (128x2)  : %6.1f GB/s (%.1f%% of 256 GB/s)\n",
              copy_gbs, 100.0 * copy_gbs / 256.0);

  // MALL-hot Read (16 MiB)
  const size_t bytes_mall = 16ull << 20;
  for (int r = 0; r < 10; ++r)
    stream_read_kernel<<<blocks, 256>>>(buf_a, sink, bytes_mall / 16);
  (void)hipDeviceSynchronize();
  (void)hipEventRecord(e0);
  for (int r = 0; r < 200; ++r)
    stream_read_kernel<<<blocks, 256>>>(buf_a, sink, bytes_mall / 16);
  (void)hipEventRecord(e1);
  (void)hipEventSynchronize(e1);
  (void)hipEventElapsedTime(&ms, e0, e1);
  double mall_gbs = (double)bytes_mall * 200 / (ms * 1e-3) / 1e9;
  std::printf("MALL-Hot Read   ( 16 MiB): %6.1f GB/s (%.2fx DRAM)\n",
              mall_gbs, mall_gbs / 256.0);

  // WMMA FP16->FP32 peak
  const int w_blocks = prop.multiProcessorCount * 8;
  const int w_iters = 8192;
  // 8 waves/WG * 4 wmma/iter * 8192 FLOPs/wmma
  const double wmma_flops =
      (double)w_blocks * (256 / 32) * w_iters * 4.0 * (2.0 * 16 * 16 * 16);
  wmma_peak_kernel<<<w_blocks, 256>>>(fout, 256);
  (void)hipDeviceSynchronize();
  (void)hipEventRecord(e0);
  for (int r = 0; r < 10; ++r)
    wmma_peak_kernel<<<w_blocks, 256>>>(fout, w_iters);
  (void)hipEventRecord(e1);
  (void)hipEventSynchronize(e1);
  (void)hipEventElapsedTime(&ms, e0, e1);
  double wmma_tf = wmma_flops * 10.0 / (ms * 1e-3) / 1e12;
  std::printf("FP16 WMMA Peak           : %6.2f TFLOPS (%.1f%% of 59.39 TF)\n",
              wmma_tf, 100.0 * wmma_tf / 59.392);

  // FP32 FMA peak
  const int f_iters = 32768;
  const double fp32_flops =
      (double)w_blocks * 256.0 * f_iters * 8.0 * 2.0;
  fp32_peak_kernel<<<w_blocks, 256>>>(fout, 256);
  (void)hipDeviceSynchronize();
  (void)hipEventRecord(e0);
  for (int r = 0; r < 10; ++r)
    fp32_peak_kernel<<<w_blocks, 256>>>(fout, f_iters);
  (void)hipEventRecord(e1);
  (void)hipEventSynchronize(e1);
  (void)hipEventElapsedTime(&ms, e0, e1);
  double fp32_tf = fp32_flops * 10.0 / (ms * 1e-3) / 1e12;
  std::printf("FP32 FMA Peak            : %6.2f TFLOPS (%.1f%% of 29.70 TF 2x / %.1f%% of 14.85 TF 1x)\n",
              fp32_tf, 100.0 * fp32_tf / 29.696, 100.0 * fp32_tf / 14.848);

  (void)hipFree(buf_a);
  (void)hipFree(buf_b);
  (void)hipFree(sink);
  (void)hipFree(fout);
  return 0;
}
