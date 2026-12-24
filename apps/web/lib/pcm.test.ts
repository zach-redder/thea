import assert from 'node:assert/strict'
import { test } from 'node:test'

import { decodePcm16, loudness } from './pcm.ts'

test('decodes little-endian 16-bit samples to -1..1', () => {
  const bytes = Buffer.from([0x00, 0x00, 0xff, 0x7f, 0x00, 0x80, 0x00, 0xc0])
  const samples = [...decodePcm16(bytes.toString('base64'))]
  assert.deepEqual(
    samples.map((s) => Math.round(s * 100) / 100),
    [0, 1, -1, -0.5],
  )
})

test('a stray last byte is dropped, not misread', () => {
  assert.equal(decodePcm16(Buffer.from([0, 0, 7]).toString('base64')).length, 1)
})

test('loudness is 0 for silence and grows with the signal', () => {
  assert.equal(loudness(new Float32Array(8)), 0)
  assert.equal(loudness(new Float32Array([0.5, -0.5])), 0.5)
})
