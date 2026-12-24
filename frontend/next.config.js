/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  // The app does not use next/image, so its optimisation endpoint stays off.
  images: { unoptimized: true },
};

module.exports = nextConfig;
