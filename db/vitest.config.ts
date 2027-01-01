import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    environment: 'node',
    include: ['tests/**/*.test.ts'],
    // Emulator I/O: nới timeout cho lần chạy đầu (tải jar, khởi động chậm)
    testTimeout: 15_000,
    hookTimeout: 30_000,
    // Rules test dùng chung 1 emulator — chạy tuần tự cho ổn định
    fileParallelism: false,
  },
});
