import { useEffect, useState, type ReactNode } from 'react'
import './App.css'

type ImageRecord = {
  image_id: string
  filename: string
  width: number
  height: number
  file_size: number
  upload_timestamp: string
}

type Operation = 'grayscale' | 'resize' | 'blur'

type ProcessResult = {
  output_image_id: string
  operation: Operation
  width: number
  height: number
  processing_time: number
}

type WorkloadResult = {
  id: string
  completed_jobs: number
  total_duration: number
  status: string
}

type ApiEnvelope<T> = {
  success: boolean
  data: T
  error?: { code: string; message: string }
}

type IconName = 'stack' | 'upload' | 'image' | 'wand' | 'download' | 'play' | 'stop' | 'refresh' | 'arrow'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api'

async function readApiResponse<T>(response: Response): Promise<T> {
  let payload: ApiEnvelope<T>
  try {
    payload = (await response.json()) as ApiEnvelope<T>
  } catch {
    throw new Error(`The server returned an unexpected response (${response.status}).`)
  }
  if (!response.ok || !payload.success) {
    throw new Error(payload.error?.message ?? `Request failed (${response.status}).`)
  }
  return payload.data
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  return readApiResponse<T>(await fetch(`${API_BASE_URL}${path}`, init))
}

function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  const content: Record<IconName, ReactNode> = {
    stack: <><rect x="4" y="4" width="13" height="13" rx="2" /><path d="M8 20h9a3 3 0 0 0 3-3V8" /></>,
    upload: <><path d="M12 16V4m0 0L7 9m5-5 5 5" /><path d="M20 16.5v2A1.5 1.5 0 0 1 18.5 20h-13A1.5 1.5 0 0 1 4 18.5v-2" /></>,
    image: <><rect x="3" y="3" width="18" height="18" rx="3" /><circle cx="8.5" cy="8.5" r="1.5" /><path d="m21 15-5-5L5 21" /></>,
    wand: <><path d="m15 4 5 5M4 20 17 7m-2-3 5 5M5 5l1 2 2 1-2 1-1 2-1-2-2-1 2-1 1-2Zm12 11 1.5 2.5L21 20l-2.5 1.5L17 24l-1.5-2.5L13 20l2.5-1.5L17 16Z" /></>,
    download: <><path d="M12 4v11m0 0 4-4m-4 4-4-4" /><path d="M5 17v3h14v-3" /></>,
    play: <path d="m8 5 11 7-11 7V5Z" />,
    stop: <rect x="6" y="6" width="12" height="12" rx="2" />,
    refresh: <><path d="M20 7v5h-5" /><path d="M4.7 9A8 8 0 0 1 19 6.5L20 12M4 17v-5h5" /><path d="M19.3 15A8 8 0 0 1 5 17.5L4 12" /></>,
    arrow: <><path d="M5 12h14" /><path d="m13 6 6 6-6 6" /></>,
  }

  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {content[name]}
    </svg>
  )
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function App() {
  const [images, setImages] = useState<ImageRecord[]>([])
  const [selectedId, setSelectedId] = useState('')
  const [apiReady, setApiReady] = useState<boolean | null>(null)
  const [operation, setOperation] = useState<Operation>('grayscale')
  const [width, setWidth] = useState(800)
  const [height, setHeight] = useState(600)
  const [blurRadius, setBlurRadius] = useState(2)
  const [iterations, setIterations] = useState(3)
  const [workers, setWorkers] = useState(1)
  const [uploading, setUploading] = useState(false)
  const [processing, setProcessing] = useState(false)
  const [runningWorkload, setRunningWorkload] = useState(false)
  const [stoppingWorkload, setStoppingWorkload] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [processResult, setProcessResult] = useState<ProcessResult | null>(null)
  const [workloadResult, setWorkloadResult] = useState<WorkloadResult | null>(null)

  const selectedImage = images.find((image) => image.image_id === selectedId)

  async function refreshImages() {
    const records = await apiRequest<ImageRecord[]>('/images')
    setImages(records)
    setSelectedId((current) =>
      records.some((image) => image.image_id === current)
        ? current
        : records[0]?.image_id ?? '',
    )
  }

  useEffect(() => {
    void apiRequest<{ status: string; database: string }>('/health')
      .then(() => setApiReady(true))
      .catch(() => setApiReady(false))
    void refreshImages().catch((requestError: Error) => setError(requestError.message))
  }, [])

  async function uploadImage(file?: File) {
    if (!file) return
    setError('')
    setNotice('')
    setProcessResult(null)
    setWorkloadResult(null)
    if (file.size > 15 * 1024 * 1024) {
      setError('That file is over the 15 MB upload limit.')
      return
    }

    setUploading(true)
    try {
      const body = new FormData()
      body.append('file', file)
      const image = await apiRequest<ImageRecord>('/images/upload', {
        method: 'POST',
        body,
      })
      setImages((current) => [image, ...current.filter((item) => item.image_id !== image.image_id)])
      setSelectedId(image.image_id)
      setNotice(`${image.filename} is ready to process.`)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Upload failed.')
    } finally {
      setUploading(false)
    }
  }

  async function processSelectedImage() {
    if (!selectedImage) return
    setError('')
    setNotice('')
    setProcessing(true)
    try {
      const body: Record<string, string | number> = { operation }
      if (operation === 'resize') {
        body.width = width
        body.height = height
      } else if (operation === 'blur') {
        body.blur_radius = blurRadius
      }
      const result = await apiRequest<ProcessResult>(
        `/images/${selectedImage.image_id}/process`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        },
      )
      setProcessResult(result)
      setNotice('Processing complete. Your PNG is ready to download.')
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Image processing failed.')
    } finally {
      setProcessing(false)
    }
  }

  async function runWorkload() {
    if (!selectedImage) return
    setError('')
    setNotice('')
    setWorkloadResult(null)
    setRunningWorkload(true)
    try {
      const result = await apiRequest<WorkloadResult>('/workload/cpu', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          image_id: selectedImage.image_id,
          iterations,
          workers,
        }),
      })
      setWorkloadResult(result)
      setNotice(
        result.status === 'stopped'
          ? 'Workload stopped after the active operation finished.'
          : 'Workload completed successfully.',
      )
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Workload failed.')
    } finally {
      setRunningWorkload(false)
      setStoppingWorkload(false)
    }
  }

  async function stopWorkload() {
    setStoppingWorkload(true)
    try {
      const result = await apiRequest<{ stopped: boolean }>('/workload/stop', {
        method: 'POST',
      })
      if (!result.stopped) {
        setNotice('No active workload was running.')
        setStoppingWorkload(false)
      } else {
        setNotice('Stop requested. The current image operation will finish first.')
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Could not stop workload.')
      setStoppingWorkload(false)
    }
  }

  function downloadProcessedImage() {
    if (selectedImage && processResult) {
      window.location.assign(`${API_BASE_URL}/images/${selectedImage.image_id}/download`)
    }
  }

  function selectImage(imageId: string) {
    setSelectedId(imageId)
    setProcessResult(null)
    setWorkloadResult(null)
    setError('')
    setNotice('')
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Image Lab home">
          <span className="brand-mark"><Icon name="stack" size={20} /></span>
          <span>IMAGE<span className="brand-light">LAB</span></span>
        </a>
        <div className="topbar-meta">
          <span className="topbar-caption">TELEMETRY WORKLOAD STUDIO</span>
          <span className={`api-status ${apiReady ? 'is-ready' : apiReady === false ? 'is-offline' : ''}`}>
            <span className="status-dot" />
            {apiReady === null ? 'Checking API' : apiReady ? 'API connected' : 'API unavailable'}
          </span>
        </div>
      </header>

      <main className="workspace">
        <section className="intro">
          <div className="intro-copy">
            <p className="eyebrow"><span className="eyebrow-line" /> IMAGE PROCESSING / 01</p>
            <h1>Make your pixels<br /><span>work harder.</span></h1>
            <p className="intro-description">
              Transform images and generate controlled CPU workloads, all from one place.
            </p>
          </div>
          <div className="intro-stat">
            <span className="stat-label">LIBRARY</span>
            <strong>{String(images.length).padStart(2, '0')}</strong>
            <span className="stat-caption">images stored</span>
          </div>
          <div className="intro-decoration" aria-hidden="true">
            <div className="orbit orbit-one" />
            <div className="orbit orbit-two" />
            <div className="orbit-core"><Icon name="image" size={34} /></div>
            <span className="orbit-tag">PNG · JPG</span>
          </div>
        </section>

        {(error || notice) && (
          <div className={`feedback ${error ? 'feedback-error' : 'feedback-success'}`} role={error ? 'alert' : 'status'}>
            <span className="feedback-mark">{error ? '!' : '✓'}</span>
            <span>{error || notice}</span>
            <button type="button" className="feedback-dismiss" onClick={() => { setError(''); setNotice('') }} aria-label="Dismiss message">×</button>
          </div>
        )}

        <div className="dashboard-grid">
          <aside className="panel library-panel">
            <div className="panel-heading">
              <div>
                <p className="panel-kicker">01 / SOURCE</p>
                <h2>Image library</h2>
              </div>
              <button
                type="button"
                className="icon-button"
                onClick={() => void refreshImages().catch((requestError: Error) => setError(requestError.message))}
                aria-label="Refresh image library"
                title="Refresh image library"
              >
                <Icon name="refresh" />
              </button>
            </div>

            <label className={`upload-zone ${uploading ? 'is-uploading' : ''}`}>
              <input
                type="file"
                accept="image/png,image/jpeg,.jpg,.jpeg"
                disabled={uploading}
                onChange={(event) => {
                  void uploadImage(event.currentTarget.files?.[0])
                  event.currentTarget.value = ''
                }}
              />
              <span className="upload-icon"><Icon name="upload" size={21} /></span>
              <span className="upload-title">{uploading ? 'Uploading image…' : 'Drop in an image'}</span>
              <span className="upload-subtitle">or <span>browse files</span> · PNG or JPG, up to 15 MB</span>
            </label>

            <div className="library-label">
              <span>YOUR IMAGES</span>
              <span className="count-pill">{images.length}</span>
            </div>

            {images.length === 0 ? (
              <div className="empty-library">
                <div className="empty-icon"><Icon name="image" size={20} /></div>
                <p>No images yet</p>
                <span>Upload an image to start building your library.</span>
              </div>
            ) : (
              <div className="image-list">
                {images.map((image) => (
                  <button
                    type="button"
                    key={image.image_id}
                    className={`image-row ${image.image_id === selectedId ? 'is-selected' : ''}`}
                    onClick={() => selectImage(image.image_id)}
                  >
                    <span className="image-row-icon"><Icon name="image" size={18} /></span>
                    <span className="image-row-copy">
                      <strong title={image.filename}>{image.filename}</strong>
                      <span>{image.width} × {image.height} <i /> {formatBytes(image.file_size)}</span>
                    </span>
                    <Icon name="arrow" size={16} />
                  </button>
                ))}
              </div>
            )}
          </aside>

          <section className="panel processor-panel">
            <div className="panel-heading">
              <div>
                <p className="panel-kicker">02 / TRANSFORM</p>
                <h2>Image processor</h2>
              </div>
              <span className="panel-index">PIL / 03 OPS</span>
            </div>

            {selectedImage ? (
              <>
                <div className="selected-image">
                  <div className="selected-preview"><Icon name="image" size={26} /></div>
                  <div className="selected-copy">
                    <span className="selected-label">SELECTED IMAGE</span>
                    <strong title={selectedImage.filename}>{selectedImage.filename}</strong>
                    <span>{selectedImage.width} × {selectedImage.height} px <i /> {formatBytes(selectedImage.file_size)}</span>
                  </div>
                  <span className="file-format">{selectedImage.filename.split('.').pop()?.toUpperCase()}</span>
                </div>

                <div className="field-label">CHOOSE OPERATION</div>
                <div className="operation-options" role="group" aria-label="Image operation">
                  {([
                    ['grayscale', 'Mono', 'Remove color'],
                    ['resize', 'Resize', 'Change dimensions'],
                    ['blur', 'Blur', 'Soften details'],
                  ] as const).map(([value, title, description]) => (
                    <button
                      type="button"
                      key={value}
                      className={`operation-option ${operation === value ? 'is-active' : ''}`}
                      onClick={() => setOperation(value)}
                      aria-pressed={operation === value}
                    >
                      <span className="operation-radio"><span /></span>
                      <strong>{title}</strong>
                      <small>{description}</small>
                    </button>
                  ))}
                </div>

                <div className="parameters">
                  {operation === 'resize' ? (
                    <>
                      <label className="input-field">
                        <span>WIDTH <small>PX</small></span>
                        <input type="number" min="1" max="10000" value={width} onChange={(event) => setWidth(Number(event.target.value))} />
                      </label>
                      <label className="input-field">
                        <span>HEIGHT <small>PX</small></span>
                        <input type="number" min="1" max="10000" value={height} onChange={(event) => setHeight(Number(event.target.value))} />
                      </label>
                    </>
                  ) : operation === 'blur' ? (
                    <label className="input-field input-field-wide">
                      <span>BLUR RADIUS <small>0–100</small></span>
                      <input type="number" min="0" max="100" step="0.5" value={blurRadius} onChange={(event) => setBlurRadius(Number(event.target.value))} />
                    </label>
                  ) : (
                    <div className="parameter-note"><span className="note-dot" /> No additional parameters needed</div>
                  )}
                  <button
                    type="button"
                    className="primary-button process-button"
                    onClick={() => void processSelectedImage()}
                    disabled={processing || !apiReady}
                  >
                    <Icon name="wand" size={17} />
                    {processing ? 'Processing…' : 'Process image'}
                    {!processing && <Icon name="arrow" size={16} />}
                  </button>
                </div>

                {processResult && (
                  <div className="result-strip">
                    <div className="result-check">✓</div>
                    <div className="result-copy">
                      <strong>Processed successfully</strong>
                      <span>{processResult.width} × {processResult.height} px · {processResult.processing_time.toFixed(3)} sec</span>
                    </div>
                    <button type="button" className="download-button" onClick={downloadProcessedImage} aria-label="Download processed image">
                      <Icon name="download" size={17} />
                      <span>Download</span>
                    </button>
                  </div>
                )}
              </>
            ) : (
              <div className="empty-processor">
                <span className="empty-processor-icon"><Icon name="wand" size={24} /></span>
                <strong>Your canvas is waiting</strong>
                <span>Select an image from the library or upload a new one to begin.</span>
              </div>
            )}
          </section>

          <section className="panel workload-panel">
            <div className="workload-heading">
              <div>
                <p className="panel-kicker">03 / LOAD TEST</p>
                <h2>CPU workload</h2>
              </div>
              <span className="workload-pulse"><span /> CONTROLLED</span>
            </div>
            <p className="workload-description">
              Cycle through image operations to generate a measurable processing workload.
            </p>

            <div className="workload-fields">
              <label className="input-field">
                <span>ITERATIONS <small>1–10</small></span>
                <input type="number" min="1" max="10" value={iterations} onChange={(event) => setIterations(Number(event.target.value))} />
              </label>
              <label className="input-field">
                <span>WORKERS <small>1–4</small></span>
                <input type="number" min="1" max="4" value={workers} onChange={(event) => setWorkers(Number(event.target.value))} />
              </label>
            </div>

            <div className="workload-actions">
              <button
                type="button"
                className="primary-button workload-run"
                onClick={() => void runWorkload()}
                disabled={!selectedImage || runningWorkload || !apiReady}
              >
                <Icon name="play" size={16} />
                {runningWorkload ? 'Workload running…' : 'Run workload'}
              </button>
              <button
                type="button"
                className="stop-button"
                onClick={() => void stopWorkload()}
                disabled={!runningWorkload || stoppingWorkload}
              >
                <Icon name="stop" size={15} />
                {stoppingWorkload ? 'Stopping…' : 'Stop'}
              </button>
            </div>

            {workloadResult ? (
              <div className={`workload-result ${workloadResult.status === 'stopped' ? 'is-stopped' : ''}`}>
                <span className="workload-result-indicator" />
                <div><strong>{workloadResult.status === 'stopped' ? 'Workload stopped' : 'Run complete'}</strong><span>{workloadResult.completed_jobs} jobs · {workloadResult.total_duration.toFixed(3)} sec</span></div>
              </div>
            ) : (
              <div className="workload-footnote">
                <span className="footnote-icon">i</span>
                Jobs cycle through grayscale, resize, and blur. Maximum 4 concurrent workers.
              </div>
            )}
          </section>
        </div>

        <footer className="app-footer">
          <span>IMAGE LAB <i /> PROCESSING API</span>
          <span>BUILT FOR CONTROLLED WORKLOADS</span>
        </footer>
      </main>
    </div>
  )
}

export default App
