/** @type {import('next').NextConfig} */
const nextConfig = {
	// Standalone output produces a minimal server bundle for the Docker image.
	output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
};

export default nextConfig;
