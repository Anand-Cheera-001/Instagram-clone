# Instagram Clone (WeShare)

A social-media web app built with **FastAPI**, **Firestore**, **Firebase Authentication** and **Cloud Storage**.

## Features
- Email/password sign-up and login (Firebase Auth, ID-token verification server-side)
- User profiles with followers / following
- Follow and unfollow users
- Timeline of posts from followed users
- Image post uploads to Cloud Storage
- Comments on posts
- User search

## Tech stack
- Python, FastAPI, Jinja2 templates, vanilla CSS/JS
- Google Cloud Firestore, Cloud Storage, Firebase Auth

## Setup
1. Create a Firebase/Google Cloud project; enable Firestore, Storage and Email/Password auth.
2. Put your web config in `static/js/firebase-login.js` (placeholders provided).
3. Set environment variables: `GOOGLE_CLOUD_PROJECT`, optionally `FIREBASE_STORAGE_BUCKET`, and authenticate with Application Default Credentials (`gcloud auth application-default login`). Never commit service-account keys.
4. Install and run:
   ```bash
   pip install -r requirements.txt
   uvicorn main:app --reload
   ```
