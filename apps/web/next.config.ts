import type { NextConfig } from 'next'

const API = process.env.NEXT_PUBLIC_THEA_API_URL ?? 'http://localhost:8000'

const nextConfig: NextConfig = {
  // Self-contained server bundle for the Docker image.
  output: 'standalone',
  async headers() {
    return [
      {
        source: '/(.*)',
        headers: [
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'X-Frame-Options', value: 'DENY' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
        ],
      },
      {
        // The hologram sees the camera while things are moved by hand, and the hand tracker reports its use to Google
        // unless it's stopped: from there only THEA herself can be reached.
        source: '/hologram',
        headers: [
          {
            key: 'Content-Security-Policy',
            value: `connect-src 'self' ${API} ${API.replace(/^http/, 'ws')} blob: data:; img-src 'self' blob: data:`,
          },
        ],
      },
      {
        // A cached worker would keep running old code after an update.
        source: '/sw.js',
        headers: [
          { key: 'Content-Type', value: 'application/javascript; charset=utf-8' },
          { key: 'Cache-Control', value: 'no-cache, no-store, must-revalidate' },
        ],
      },
    ]
  },
}

export default nextConfig
