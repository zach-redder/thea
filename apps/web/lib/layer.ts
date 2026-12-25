/**
 * The hologram page's line to the desktop app (apps/desktop/src-tauri/src/layer.rs). In an ordinary browser every
 * call does nothing, so the page can be looked at there too.
 */

import type { Screen } from '@/lib/hologram'

export type Box = { left: number; top: number; width: number; height: number }

/** Where she is at work on the PC, and with what. In the page's own pixels. */
export type Act =
  | { do: 'hands'; screen: Box }
  | { do: 'hands_off' }
  | { do: 'move'; x: number; y: number }
  | { do: 'click'; x: number; y: number; how: 'once' | 'twice' | 'right' }
  | { do: 'scroll'; amount: number }
  | { do: 'type'; letters: number }
  | { do: 'press'; keys: string }
  | { do: 'look'; screen: Box; text?: string }
  | { do: 'open' | 'read' | 'command' | 'files'; text: string }
  | { do: 'window'; text: string; screen?: Box; leaving?: boolean }

type Invoke = <T>(command: string, args?: Record<string, unknown>) => Promise<T>

function invoke<T>(command: string, args?: Record<string, unknown>): Promise<T | null> {
  const app = (window as { __TAURI__?: { core?: { invoke?: Invoke } } }).__TAURI__
  return app?.core?.invoke?.<T>(command, args).catch(() => null) ?? Promise.resolve(null)
}

/** This page is the see-through layer over the PC's screens. */
export const inHologram = (): boolean => typeof window !== 'undefined' && '__THEA_LAYER__' in window

/** The page is up. Answers with where the screens are. */
export const ready = () => invoke<Screen[]>('layer_ready')
/** Which parts can be touched; the mouse goes through the rest. */
export const solid = (parts: { x: number; y: number; width: number; height: number }[]) =>
  void invoke('layer_solid', { parts })
/** Takes the keyboard, or gives it back. */
export const keys = (on: boolean) => void invoke('layer_keys', { on })
export const openDashboard = () => void invoke('layer_open')
export const hide = () => void invoke('layer_hide')

/** Hears `thea:<name>` from the app. */
export function on<T>(name: string, listener: (detail: T) => void): () => void {
  const heard = (event: Event) => listener((event as CustomEvent<T>).detail)
  window.addEventListener(`thea:${name}`, heard)
  return () => window.removeEventListener(`thea:${name}`, heard)
}
