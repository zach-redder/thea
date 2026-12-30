import { theaApi } from '@/lib/api-client'

export type PushState =
  | 'on'
  | 'off'
  | 'blocked' // turned down in the browser's own settings
  | 'install-first' // iPhone and iPad only allow it for apps on the Home Screen
  | 'unsupported'
  | 'not-set-up' // the server has no VAPID keys

const supported = () =>
  'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window

const isApplePhone = () =>
  /iPhone|iPad/.test(navigator.userAgent) ||
  (navigator.userAgent.includes('Mac') && navigator.maxTouchPoints > 1)

function deviceName(): string {
  const ua = navigator.userAgent
  if (isApplePhone()) return ua.includes('iPhone') ? 'iPhone' : 'iPad'
  if (ua.includes('Android')) return 'Android'
  if (ua.includes('Windows')) return 'Windows'
  return ua.includes('Mac') ? 'Mac' : 'Browser'
}

function decodeKey(key: string): Uint8Array<ArrayBuffer> {
  const base64 = key.replace(/-/g, '+').replace(/_/g, '/')
  return Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))
}

function sameKey(a: ArrayBuffer | null, b: Uint8Array): boolean {
  if (!a || a.byteLength !== b.length) return false
  return new Uint8Array(a).every((byte, i) => byte === b[i])
}

async function register(subscription: PushSubscription) {
  const { endpoint, keys } = subscription.toJSON()
  if (!endpoint || !keys?.p256dh || !keys.auth) throw new Error('incomplete subscription')
  await theaApi.pushSubscribe({
    endpoint,
    keys: { p256dh: keys.p256dh, auth: keys.auth },
    device: deviceName(),
  })
}

export async function installServiceWorker() {
  if (!('serviceWorker' in navigator)) return
  await navigator.serviceWorker.register('/sw.js', { scope: '/', updateViaCache: 'none' })
}

/** Where this device stands. When it's on, also reminds the server, in case it lost the address. */
export async function pushState(): Promise<PushState> {
  if (!supported()) return isApplePhone() ? 'install-first' : 'unsupported'
  const { publicKey } = await theaApi.pushKey()
  if (!publicKey) return 'not-set-up'
  if (Notification.permission === 'denied') return 'blocked'
  const registration = await navigator.serviceWorker.ready
  const current = await registration.pushManager.getSubscription()
  if (!current || !sameKey(current.options.applicationServerKey, decodeKey(publicKey))) return 'off'
  await register(current)
  return 'on'
}

/** Call from a tap: browsers only ask for permission in answer to one. */
export async function turnOnPush(): Promise<PushState> {
  const permission = await Notification.requestPermission()
  if (permission !== 'granted') return permission === 'denied' ? 'blocked' : 'off'
  const { publicKey } = await theaApi.pushKey()
  if (!publicKey) return 'not-set-up'
  const { pushManager } = await navigator.serviceWorker.ready
  // Left over from a different server key: the browser refuses a new one until it's gone.
  await (await pushManager.getSubscription())?.unsubscribe()
  const subscription = await pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: decodeKey(publicKey),
  })
  try {
    await register(subscription)
  } catch (err) {
    await subscription.unsubscribe() // the server doesn't know it, so it must not look like it's on
    throw err
  }
  return 'on'
}

export async function turnOffPush(): Promise<PushState> {
  const { pushManager } = await navigator.serviceWorker.ready
  const subscription = await pushManager.getSubscription()
  if (subscription) {
    await theaApi.pushUnsubscribe(subscription.endpoint)
    await subscription.unsubscribe()
  }
  return 'off'
}
