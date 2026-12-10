# Discipline Backend & Release Guide

Production-ready FastAPI + SQLAlchemy backend for **Discipline**, plus a step-by-step guide to host it for free and share the finished Flutter app with your friend.

---

## 1. Host the Backend for Free (Render + Neon Postgres — ~5 minutes)

Because free containers restart periodically, pair **Render** (free API server) with **Neon** (free persistent PostgreSQL):

### A. Create a Free Postgres Database on Neon
1. Go to https://neon.tech and create a free account + project named `discipline`.
2. Copy the **Connection string** (looks like `postgresql://user:pass@ep-xxxx.us-east-2.aws.neon.tech/neondb?sslmode=require`).

### B. Deploy `ToDo-Backend` to Render
1. Push this repo (or just `ToDo-Backend`) to GitHub.
2. Go to https://render.com → **New +** → **Web Service** → select your GitHub repo.
   - **Root Directory**: `ToDo-Backend` (if monorepo)
   - **Runtime**: `Python 3`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Instance Type**: `Free`
   - **Health Check Path**: `/health`
3. Under **Environment Variables**, add:
   - `APP_NAME` = `Discipline API`
   - `ENVIRONMENT` = `production`
   - `DATABASE_URL` = *(paste your Neon connection string)*
   - `JWT_SECRET` = *(any random 40+ character string)*
   - `CORS_ORIGINS` = `*`
4. Click **Create Web Service**. Once live, open `https://<your-app>.onrender.com/health` — it should return `{"status":"healthy"}`.

*(Tip: Render free tier sleeps after 15 mins of inactivity and wakes in ~20s on the first request. Want instant zero-sleep? Use a free UptimeRobot ping every 14 mins to `/health`, or deploy on Koyeb using the included `Dockerfile`!)*

---

## 2. Point the Flutter App to Your Live Backend

Edit `ToDo-Frontend/lib/config.dart`:
```dart
const String defaultApiBaseUrl = 'https://<your-app>.onrender.com/api/v1';
```
*(You can also change/test it live inside the app under **Settings → Server URL**!)*

---

## 3. Export & Send the Finished App to Your Friend

### Android (Fastest — Direct APK)
```bash
cd ToDo-Frontend
flutter build apk --release
```
Send the generated file `ToDo-Frontend/build/app/outputs/flutter-apk/app-release.apk` to your friend via WhatsApp / Drive / AirDrop!

### iOS (Cleanest — TestFlight)
1. Open `ToDo-Frontend/ios/Runner.xcworkspace` in Xcode.
2. Select **Runner → Signing & Capabilities** and pick your Apple Developer Team & unique Bundle ID (e.g. `com.yourname.discipline`).
3. Run:
   ```bash
   cd ToDo-Frontend
   flutter build ipa --release
   ```
4. Upload to App Store Connect (Xcode Organizer or Transporter) and invite your friend via **TestFlight** (free with an Apple Developer account — or install directly onto their iPhone via Xcode cable for free with a personal Apple ID!).
