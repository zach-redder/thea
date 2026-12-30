/** Base64 of raw 16-bit little-endian mono samples -> what Web Audio plays. */
export function decodePcm16(base64: string): Float32Array<ArrayBuffer> {
  const binary = atob(base64)
  const samples = new Float32Array(binary.length >> 1)
  for (let i = 0; i < samples.length; i++) {
    const value = binary.charCodeAt(i * 2) | (binary.charCodeAt(i * 2 + 1) << 8)
    samples[i] = (value > 0x7fff ? value - 0x10000 : value) / 0x8000
  }
  return samples
}

/** Root mean square of a stretch of audio, 0..1. */
export function loudness(samples: Float32Array): number {
  let sum = 0
  for (const s of samples) sum += s * s
  return Math.sqrt(sum / samples.length)
}
