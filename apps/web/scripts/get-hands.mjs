// Puts what finds hands in the camera picture into public/hands (not in git): the program from the installed package and
// the model from Google, checked. They're served from here so the hologram never has to load anything from elsewhere.
// Without a connection the build goes on; only moving things by hand is missing then.
import { createHash } from 'node:crypto'
import { copyFile, mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'

const URL_ =
  'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task'
const SHA256 = 'fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1'

const web = path.resolve(import.meta.dirname, '..')
const to = path.join(web, 'public', 'hands')
const from = path.join(web, 'node_modules', '@mediapipe', 'tasks-vision', 'wasm')
const good = (data) => createHash('sha256').update(data).digest('hex') === SHA256

await mkdir(to, { recursive: true })
for (const name of ['vision_wasm_internal.js', 'vision_wasm_internal.wasm'])
  await copyFile(path.join(from, name), path.join(to, name))

const model = path.join(to, 'hand_landmarker.task')
const here = await readFile(model).catch(() => null)
if (!here || !good(here)) {
  try {
    const answer = await fetch(URL_, { signal: AbortSignal.timeout(60_000) })
    const data = Buffer.from(await answer.arrayBuffer())
    if (!good(data)) throw new Error("what came back isn't the model that was tested")
    await writeFile(model, data)
  } catch (err) {
    console.warn(`No hand control in this build: ${err.message}`)
  }
}
