import { fileURLToPath } from "node:url";

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Next generates an AGENTS.md rules file by default; this project does not want one.
  agentRules: false,
  // This folder is the project root; without it Turbopack walks up and finds
  // an unrelated package-lock.json outside the repository.
  turbopack: {
    root: fileURLToPath(new URL(".", import.meta.url)),
  },
};

export default nextConfig;
