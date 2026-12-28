import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  ...(process.env.NEXT_PUBLIC_PORTFOLIO === "1" ? {
    output: "export" as const,
    experimental: { cpus: 1 },
    devIndicators: false as const,
  } : {}),
  transpilePackages: ["react-markdown", "remark-gfm"],
};

export default nextConfig;
