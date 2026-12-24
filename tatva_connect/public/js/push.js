// TATVA: the ONE push layer every app loads (CRM, Helpdesk) through tatva_connect.notifications.api.push_client — prompt only from a tap, silent re-register once allowed, every failure shown, off unregisters. Both apps share one address, so one browser holds one registration.
const API = 'tatva_connect.notifications.api.'
// The worker the CRM build ships, at Firebase's own push scope, so it never competes with the app's worker; moving either loses every device registered so far.
const SW_URL = '/assets/crm/frontend/firebase-messaging-sw.js'
const SW_SCOPE = '/assets/crm/frontend/firebase-cloud-messaging-push-scope'
// The version that worker imports; the two move together.
const FIREBASE = 'https://www.gstatic.com/firebasejs/12.15.0/'
// The worker's word for "open this path here", sent to an open CRM window instead of opening another.
const PUSH_OPEN = 'tatva-push-open'

// A person who turns this device off is remembered on this device only, so a reload never re-registers it.
const OFF_KEY = 'tatva:push-device-off'
// Who this browser last registered, with which token and when, so an app open re-registers only when one changed or a day passed.
const REGISTERED_KEY = 'tatva:push-registered'
const NOBODY = { user: '', token: '', at: 0 }
// Daily, as Firebase advises keeping tokens fresh server-side; it also restores a row the server dropped.
const REFRESH_MS = 24 * 60 * 60 * 1000

const isOff = () => localStorage.getItem(OFF_KEY) === 'true'
const setOff = (off) => localStorage.setItem(OFF_KEY, String(off))
const remember = (row) => localStorage.setItem(REGISTERED_KEY, JSON.stringify(row))

function remembered() {
  try {
    return { ...NOBODY, ...JSON.parse(localStorage.getItem(REGISTERED_KEY)) }
  } catch {
    return { ...NOBODY } // an unreadable row reads as never registered: the next app open registers again
  }
}

const supported = () => 'serviceWorker' in navigator && 'Notification' in window && 'PushManager' in window

// Where a browser that has not said yes stands: blocked for good, or waiting for a tap.
const waiting = () => (Notification.permission === 'denied' ? 'blocked' : 'ask')

/**
 * One app's hold on this browser's push.
 * call(method, args) is the app's own request; user() its signed-in person; onState(state, error) draws
 * off | unsupported | ask | declined | blocked | working | on | failed; onOpen(path) routes a tapped push here.
 */
export function createPush({ call, user, onState, onOpen }) {
  let token = null // this browser's FCM token while registered, so turning push off unregisters exactly it
  let pending = null
  let followed = null // whether push was wanted when last followed

  if (onOpen) {
    navigator.serviceWorker?.addEventListener('message', (e) => {
      if (e.data?.type === PUSH_OPEN) onOpen(e.data.path)
    })
  }

  async function register() {
    const cfg = await call(API + 'get_web_config')
    if (!cfg?.enabled) return onState('off')
    const [{ getApps, initializeApp }, { getMessaging, getToken }] = await Promise.all([
      import(FIREBASE + 'firebase-app.js'),
      import(FIREBASE + 'firebase-messaging.js'),
    ])
    const registration = await navigator.serviceWorker.register(
      `${SW_URL}?config=${encodeURIComponent(JSON.stringify(cfg))}`,
      { scope: SW_SCOPE },
    )
    const fcmToken = await getToken(getMessaging(getApps()[0] || initializeApp(cfg)), {
      vapidKey: cfg.vapidKey,
      serviceWorkerRegistration: registration,
    })
    if (!fcmToken) throw new Error('Firebase gave this browser no device token.')
    const known = remembered()
    if (known.user !== user() || known.token !== fcmToken || Date.now() - known.at > REFRESH_MS) {
      await call(API + 'register_token', { fcm_token: fcmToken, device_label: navigator.userAgent.slice(0, 60) })
      remember({ user: user(), token: fcmToken, at: Date.now() })
    }
    token = fcmToken
    onState('on')
  }

  // One registration at a time; a failure is shown, never swallowed.
  function registerOnce() {
    if (!pending) {
      onState('working')
      pending = register()
        .catch((e) => {
          console.error('[tatva push]', e)
          onState('failed', e?.messages?.[0] || e?.message || String(e))
        })
        .finally(() => (pending = null))
    }
    return pending
  }

  // This browser's token, held now or stored by an earlier load, is dropped here and on the server; logout calls it while the session still stands.
  async function forget() {
    const held = token || remembered().token
    token = null
    remember(NOBODY)
    if (held) await call(API + 'unregister_token', { fcm_token: held }).catch((e) => console.error('[tatva push]', e))
  }

  return {
    forget,

    // Follow what the person's settings want each time they change, with no prompt: a browser that already said yes registers, any other waits for the tap.
    follow(settings) {
      const wants = !!settings.push.wanted
      if (wants === followed) return
      followed = wants
      if (!wants) {
        onState('off')
        return forget()
      }
      if (!supported()) return onState('unsupported')
      if (isOff()) return onState('declined')
      if (Notification.permission === 'granted') return registerOnce()
      onState(waiting())
    },

    // The tap: asking first, before any await, keeps the prompt inside the gesture iOS and Firefox require.
    async enable() {
      if (!supported()) return onState('unsupported')
      setOff(false)
      const permission = await Notification.requestPermission()
      if (permission !== 'granted') return onState(waiting())
      return registerOnce()
    },

    // The switch off: unregister this browser and remember it here.
    async disable() {
      setOff(true)
      onState('declined')
      await forget()
    },
  }
}
