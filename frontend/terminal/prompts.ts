type Scrollback = {
  buffer: { active: {
    viewportY: number;
    getLine(row: number): { translateToString(trim: boolean): string } | undefined;
  } };
  scrollToBottom(): void;
  scrollLines(delta: number): void;
  scrollPrompts(delta: number): void;
};

// Ghostty owns the OSC 133 markers and their positions after reflow. Walk
// them synchronously only on request, restoring the viewport before paint.
export function promptRows(term: Scrollback) {
  const saved = term.buffer.active.viewportY;
  const rows: { row: number; text: string }[] = [];
  try {
    term.scrollToBottom();
    let previous = term.buffer.active.viewportY;
    for (let i = 0; i < 64 && previous > 0; i++) {
      term.scrollPrompts(-1);
      const buffer = term.buffer.active;
      const row = buffer.viewportY;
      if (row >= previous) break;
      previous = row;
      const text = buffer.getLine(row)?.translateToString(true);
      if (text?.trim()) rows.push({ row, text });
    }
  } finally {
    // Ghostty scrollToLine counts from the bottom, unlike buffer row indices.
    term.scrollLines(saved - term.buffer.active.viewportY);
  }
  return rows;
}
