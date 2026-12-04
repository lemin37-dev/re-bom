/**
 * 사진 검색에 올리기 전 사진 줄이기.
 * 서버(src/rebom/embedding/prep.py)는 어차피 EXIF 회전 보정 → 긴 변 1024 이하 → JPEG 90 으로 바꿔 Gemini 에 보낸다.
 * 화면에서 같은 크기로 미리 줄이면 업로드·서버 변환이 줄고, 서버 입력은 거의 같다(12-04 비교: PSNR 32~52dB).
 * 긴 변이 1024 이하인 사진은 그대로 보낸다(서버 입력이 완전히 같도록). 줄이지 못하면 원본을 보낸다.
 */
const MAX_SIDE = 1024
const JPEG_QUALITY = 0.9

// 같은 사진으로 '더 만나기'를 부를 때 다시 줄이지 않는다
const cache = new WeakMap<File, Promise<Blob>>()

export function shrinkPhoto(file: File): Promise<Blob> {
  let out = cache.get(file)
  if (!out) {
    out = shrink(file).catch(() => file)
    cache.set(file, out)
  }
  return out
}

async function shrink(file: File): Promise<Blob> {
  if (file.type === 'image/gif') return file // 움직이는 GIF 는 서버에 맡긴다
  const bitmap = await createImageBitmap(file) // EXIF 회전을 반영한다(imageOrientation 기본 from-image)
  try {
    const scale = MAX_SIDE / Math.max(bitmap.width, bitmap.height)
    if (scale >= 1) return file
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(bitmap.width * scale)
    canvas.height = Math.round(bitmap.height * scale)
    const ctx = canvas.getContext('2d')
    if (!ctx) return file
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, 'image/jpeg', JPEG_QUALITY))
    return blob && blob.size < file.size ? blob : file
  } finally {
    bitmap.close()
  }
}
