const LONG_DASH_PATTERN = /[—–]/g

/** Заменяет длинные тире на обычный дефис в тексте всплывающих подсказок. */
export function asTooltipText(value: string): string {
  return value.replace(LONG_DASH_PATTERN, '-')
}
