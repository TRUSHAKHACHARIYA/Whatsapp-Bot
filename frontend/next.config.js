/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  // The app does not use next/image. This also switches off the /_next/image
  // endpoint, which has unpatched vulnerabilities in Next 14.
  images: { unoptimized: true },
};

module.exports = nextConfig;
