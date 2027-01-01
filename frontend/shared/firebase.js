/* =========================================
   ReSTEM AI — Firebase (nguồn duy nhất)
   =========================================
   Mọi module phải import Firebase từ file này, KHÔNG import thẳng từ gstatic.
   Nhờ vậy cả app chỉ dùng đúng 1 phiên bản SDK và 1 bản config.

   Lưu ý: apiKey của Firebase Web KHÔNG phải bí mật — nó là định danh công khai
   của project. Ranh giới bảo mật thật nằm ở firestore.rules và danh sách
   Authorized domains trong Firebase Console.
   ========================================= */

import { initializeApp, getApps, getApp } from 'https://www.gstatic.com/firebasejs/10.7.1/firebase-app.js';
import { getAuth, connectAuthEmulator } from 'https://www.gstatic.com/firebasejs/10.7.1/firebase-auth.js';
import { getFirestore, connectFirestoreEmulator } from 'https://www.gstatic.com/firebasejs/10.7.1/firebase-firestore.js';

/* firebaseConfig lấy từ nguồn cấu hình duy nhất; re-export để nơi khác vẫn
   import được từ file này như trước. */
import { firebaseConfig } from './config.js';
export { firebaseConfig };

// Explicit local test mode. `?firebaseEmulator=1` opts the current tab into
// Auth + Firestore emulators and persists across same-tab redirects. It is
// impossible to enable on a non-local hostname, so production cannot be
// redirected to a developer machine by a crafted query string.
const localHost = ['localhost', '127.0.0.1'].includes(window.location.hostname);
const requestedFirebaseMode = new URLSearchParams(window.location.search).get('firebaseEmulator');
if (localHost && requestedFirebaseMode === '1') {
    sessionStorage.setItem('firebaseEmulator', '1');
} else if (
    localHost
    && (requestedFirebaseMode === '0'
        || (requestedFirebaseMode === null && window.location.pathname.endsWith('/login.html')))
) {
    // A normal login page always means real Firebase. This prevents a stale
    // emulator opt-in from issuing tokens the real Docker backend must reject.
    sessionStorage.removeItem('firebaseEmulator');
}
const useEmulator = localHost && sessionStorage.getItem('firebaseEmulator') === '1';

// The local project id must equal FIREBASE_PROJECT_ID in
// docker-compose.emulator.yml, or the backend rejects every token.
const EMULATOR_CONFIG = { apiKey: 'local-emulator', projectId: 'restem-local' };

export const app = getApps().length
    ? getApp()
    : initializeApp(useEmulator ? EMULATOR_CONFIG : firebaseConfig);
export const auth = getAuth(app);
export const db = getFirestore(app);

if (useEmulator) {
    connectAuthEmulator(auth, 'http://127.0.0.1:9099', { disableWarnings: true });
    connectFirestoreEmulator(db, '127.0.0.1', 8080);
}

/* Re-export nguyên bề mặt SDK đang dùng, để phiên bản 10.7.1 chỉ xuất hiện ở file này. */
export {
    GoogleAuthProvider,
    signInWithPopup,
    onAuthStateChanged,
    signOut,
    createUserWithEmailAndPassword,
    signInWithEmailAndPassword,
    updateProfile
} from 'https://www.gstatic.com/firebasejs/10.7.1/firebase-auth.js';

export {
    collection,
    collectionGroup,
    doc,
    addDoc,
    setDoc,
    getDoc,
    getDocs,
    updateDoc,
    deleteDoc,
    query,
    where,
    orderBy,
    limit,
    onSnapshot,
    arrayUnion,
    arrayRemove,
    increment,
    serverTimestamp,
    deleteField,
    Timestamp
} from 'https://www.gstatic.com/firebasejs/10.7.1/firebase-firestore.js';
