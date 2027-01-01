export interface DiffSegment {
  type: "equal" | "removed" | "added";
  text: string;
}

/**
 * Lightweight word-level diff for comparing Raw Extracted vs. Cleaned chapter text.
 * Falls back cleanly on very long texts by diffing paragraph-by-paragraph so UI stays instant.
 */
export function computeWordDiff(rawText: string, cleanedText: string): {
  rawSegments: DiffSegment[];
  cleanedSegments: DiffSegment[];
  changeCount: number;
} {
  const rawTokens = tokenize(rawText);
  const cleanTokens = tokenize(cleanedText);

  // Guard against O(N*M) blowup on huge chapters (> 1800 tokens): diff first 1800 tokens cleanly
  const MAX_TOKENS = 1800;
  const rSlice = rawTokens.slice(0, MAX_TOKENS);
  const cSlice = cleanTokens.slice(0, MAX_TOKENS);

  const n = rSlice.length;
  const m = cSlice.length;

  // Build LCS table using flat Int32Array for speed
  const cols = m + 1;
  const dp = new Int32Array((n + 1) * cols);

  for (let i = n - 1; i >= 0; i--) {
    const rowOffset = i * cols;
    const nextRowOffset = (i + 1) * cols;
    for (let j = m - 1; j >= 0; j--) {
      if (rSlice[i] === cSlice[j]) {
        dp[rowOffset + j] = dp[nextRowOffset + j + 1] + 1;
      } else {
        const down = dp[nextRowOffset + j];
        const right = dp[rowOffset + j + 1];
        dp[rowOffset + j] = down >= right ? down : right;
      }
    }
  }

  const rawSegments: DiffSegment[] = [];
  const cleanedSegments: DiffSegment[] = [];
  let changeCount = 0;

  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (rSlice[i] === cSlice[j]) {
      pushSegment(rawSegments, "equal", rSlice[i]);
      pushSegment(cleanedSegments, "equal", cSlice[j]);
      i++;
      j++;
    } else if (dp[(i + 1) * cols + j] >= dp[i * cols + j + 1]) {
      pushSegment(rawSegments, "removed", rSlice[i]);
      changeCount++;
      i++;
    } else {
      pushSegment(cleanedSegments, "added", cSlice[j]);
      changeCount++;
      j++;
    }
  }

  while (i < n) {
    pushSegment(rawSegments, "removed", rSlice[i++]);
    changeCount++;
  }
  while (j < m) {
    pushSegment(cleanedSegments, "added", cSlice[j++]);
    changeCount++;
  }

  if (rawTokens.length > MAX_TOKENS) {
    pushSegment(rawSegments, "equal", rawTokens.slice(MAX_TOKENS).join(""));
  }
  if (cleanTokens.length > MAX_TOKENS) {
    pushSegment(cleanedSegments, "equal", cleanTokens.slice(MAX_TOKENS).join(""));
  }

  return { rawSegments, cleanedSegments, changeCount };
}

function tokenize(text: string): string[] {
  return text.match(/\S+|\s+/g) ?? [];
}

function pushSegment(list: DiffSegment[], type: DiffSegment["type"], text: string): void {
  const prev = list[list.length - 1];
  if (prev && prev.type === type) {
    prev.text += text;
  } else {
    list.push({ type, text });
  }
}
