export interface ModalLayer {
  id: string
  panel: HTMLElement | null
}

const stack: ModalLayer[] = []
let scrollLocks = 0

export function pushModalLayer(id: string, panel: HTMLElement | null): void {
  stack.push({ id, panel })
  scrollLocks += 1
  document.body.classList.add('no-scroll')
}

export function removeModalLayer(id: string): ModalLayer | null {
  const index = stack.findIndex((layer) => layer.id === id)
  if (index === -1) return null
  stack.splice(index, 1)
  scrollLocks = Math.max(0, scrollLocks - 1)
  if (scrollLocks === 0) document.body.classList.remove('no-scroll')
  return stack[stack.length - 1] ?? null
}

export function isTopModal(id: string): boolean {
  return stack[stack.length - 1]?.id === id
}

export function updateModalPanel(id: string, panel: HTMLElement | null): void {
  const layer = stack.find((item) => item.id === id)
  if (layer) layer.panel = panel
}
