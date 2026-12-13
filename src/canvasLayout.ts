// Position overrides are independent of the reference graph; no relationship is rewritten.
export type Point = { x: number; y: number }
export type Layout = Record<string, Point>
const prefix = 'watchdog-canvas-layout:v1:'
const limit = 100000
export function movedPoint(origin: Point, delta: Point, zoom: number): Point {
  const scale = Math.max(.01, zoom / 100)
  const clamp = (n: number) => Math.min(limit, Math.max(0, n))
  return {x: clamp(origin.x + delta.x / scale), y: clamp(origin.y + delta.y / scale)}
}
export function readLayout(root: string): Layout {
  if (!root) return {}
  try {
    const raw = JSON.parse(localStorage.getItem(prefix + root) || '{}')
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
    const result: Layout = Object.create(null)
    for (const [id, value] of Object.entries(raw)) {
      const p = value as Point
      if (p && Number.isFinite(p.x) && Number.isFinite(p.y) && p.x >= 0 && p.y >= 0 && p.x <= limit && p.y <= limit) result[id] = p
    }
    return result
  } catch { return {} }
}
export function saveLayout(root: string, layout: Layout) {
  if (!root) return
  try { localStorage.setItem(prefix + root, JSON.stringify(layout)) } catch { /* Private mode may refuse storage. */ }
}
