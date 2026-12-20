import { shallowRef } from 'vue'

export const user = shallowRef(null)

export async function request(path, options) {
  if (options?.method && options.method !== 'GET') {
    options = { ...options, headers: { ...options.headers, 'X-App-Request': '1' } }
  }
  const response = await fetch(path, options)
  if (response.status === 401) user.value = null
  return response
}
