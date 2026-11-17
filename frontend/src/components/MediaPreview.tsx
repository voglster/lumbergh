import type { MediaKind } from '../utils/media'

const CHECKERBOARD =
  'bg-[repeating-conic-gradient(#80808018_0%_25%,transparent_0%_50%)] bg-[length:20px_20px]'

/** An image, sound or video shown in place of a file's text. */
export default function MediaPreview({
  kind,
  src,
  label,
}: {
  kind: MediaKind
  src: string
  label: string
}) {
  if (kind === 'audio') {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 p-4">
        <span className="text-sm text-text-muted break-all text-center">{label}</span>
        <audio key={src} src={src} controls preload="metadata" className="w-full max-w-md" />
      </div>
    )
  }
  if (kind === 'video') {
    return (
      <div className="flex-1 overflow-auto flex items-center justify-center p-4">
        <video key={src} src={src} controls preload="metadata" className="max-w-full max-h-full" />
      </div>
    )
  }
  return (
    <div className={`flex-1 overflow-auto flex items-center justify-center p-4 ${CHECKERBOARD}`}>
      <img src={src} alt={label} className="max-w-full max-h-full object-contain" />
    </div>
  )
}
