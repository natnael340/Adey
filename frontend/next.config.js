/** @type {import('next').NextConfig} */
const nextConfig = {
  async redirects() {
    return [
      {
        source: "/dashboard/bots/:slug/widget",
        destination: "/dashboard/bots/:slug",
        permanent: false,
      },
    ];
  },
  images: {
    remotePatterns: [
      // production
      {
        hostname: "s3.us-east-2.amazonaws.com",
      },
      // development
      {
        hostname: "192.168.51.172",
      },
      {
        hostname: "localhost",
      },
    ],
  },
  output: "standalone",
};

module.exports = nextConfig;
