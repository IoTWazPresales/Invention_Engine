function resolveApiBase() {
  if (process.env.NEXT_PUBLIC_API_BASE) return process.env.NEXT_PUBLIC_API_BASE
  if (typeof window !== 'undefined') {
    return `${window.location.protocol}//${window.location.hostname}:8000`
  }
  return 'http://127.0.0.1:8000'
}

const API_BASE = resolveApiBase()

async function parseError(res: Response, method: string, path: string) {
  const body = await res.text()
  throw new Error(`${method} ${path} failed (${res.status}): ${body || res.statusText}`)
}

export async function apiGet<T>(path: string): Promise<T> {
  try {
    const res = await fetch(`${API_BASE}${path}`, { cache: 'no-store' })
    if (!res.ok) await parseError(res, 'GET', path)
    return res.json()
  } catch (err) {
    if (err instanceof TypeError) {
      throw new Error(`Network error calling ${API_BASE}${path}. Ensure API is running on port 8000 and CORS is enabled.`)
    }
    throw err
  }
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined
    })
    if (!res.ok) await parseError(res, 'POST', path)
    return res.json()
  } catch (err) {
    if (err instanceof TypeError) {
      throw new Error(`Network error calling ${API_BASE}${path}. Ensure API is running on port 8000 and CORS is enabled.`)
    }
    throw err
  }
}

export async function apiPostForm<T>(path: string, form: FormData): Promise<T> {
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      body: form
    })
    if (!res.ok) await parseError(res, 'POST form', path)
    return res.json()
  } catch (err) {
    if (err instanceof TypeError) {
      throw new Error(`Network error calling ${API_BASE}${path}. Ensure API is running on port 8000 and CORS is enabled.`)
    }
    throw err
  }
}
