from fastapi import FastAPI, Request, Form, File, UploadFile, HTTPException
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, RedirectResponse
from google.cloud import firestore, storage
from google.auth.transport.requests import Request as GoogleRequest
import datetime
import os
from google.oauth2 import id_token
from typing import Optional

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# Initializing Firestore and Storage using project ID and ADC
project_id = os.environ.get("GOOGLE_CLOUD_PROJECT", "your-project-id")
db = firestore.Client(project=project_id)
storage_client = storage.Client(project=project_id)
bucket = storage_client.bucket(os.environ.get("FIREBASE_STORAGE_BUCKET", f"{project_id}.firebasestorage.app"))

def get_current_user(request: Request) -> Optional[str]:
    token = request.cookies.get("token")
    if not token:
        return None

    # 1) Verifying the Firebase ID token
    try:
        claims = id_token.verify_firebase_token(token, GoogleRequest())
    except ValueError:
        # invalid / expired token
        return None

    # 2) Deriving a username from their email
    email = claims.get("email")
    if not email:
        return None
    username = email.split("@", 1)[0]

    # 3) Ensuring there’s a Firestore user document, creating or updating as needed:
    user_ref = db.collection("User").document(username)
    now = datetime.datetime.utcnow()
    if user_ref.get().exists:
        user_ref.update({"token": token})
    else:
        user_ref.set({
            "username":   username,
            "email":      email,
            "token":      token,
            "followers":  [],
            "following":  [],
            "created_at": now
        })

    # 4) Returning the canonical username
    return username

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    user = get_current_user(request)
    print(f"Root endpoint: User: {user}")
    if user:
        print(f"Redirecting to /timeline for user: {user}")
        return RedirectResponse(url="/timeline", status_code=303)
    print("Rendering login.html")
    return templates.TemplateResponse("login.html", {"request": request, "current_user": user})

@app.post("/signup", response_class=RedirectResponse)
async def signup(request: Request, email: str = Form(...), password: str = Form(...)):
    username = email.split("@")[0]
    token = request.cookies.get("token")
    print(f"Signup: Email: {email}, Username: {username}, Token: {token}")
    user_ref = db.collection("User").document(username)
    if user_ref.get().exists:
        print(f"Signup: User {username} already exists")
        if token:
            user_ref.update({"token": token})
            print(f"Signup: Updated token for {username}")
        return RedirectResponse(url="/timeline", status_code=303)
    user_ref.set({
        "username": username,
        "email": email,
        "token": token or "",
        "followers": [],
        "following": [],
        "created_at": datetime.datetime.now()
    })
    print(f"Signup: User {username} created with token: {token}")
    return RedirectResponse(url="/timeline", status_code=303)

@app.post("/login", response_class=RedirectResponse)
async def login(request: Request, email: str = Form(...), password: str = Form(...)):
    username = email.split("@")[0]
    token = request.cookies.get("token")
    print(f"Login: Email: {email}, Username: {username}, Token: {token}")
    user_ref = db.collection("User").document(username)
    if not user_ref.get().exists:
        print(f"Login: User {username} not found")
        raise HTTPException(status_code=404, detail="User not found")
    if token:
        user_ref.update({"token": token})
        print(f"Login: Updated token for {username}")
    return RedirectResponse(url="/timeline", status_code=303)

@app.get("/profile/{username}", response_class=HTMLResponse)
async def profile(request: Request, username: str):
    user = get_current_user(request)
    if not user:
        print("Profile: Unauthorized access, redirecting to /")
        return RedirectResponse(url="/")
    
    user_ref = db.collection("User").document(username)
    user_data = user_ref.get().to_dict()
    if not user_data:
        print(f"Profile: User {username} not found")
        raise HTTPException(status_code=404, detail="User not found")
    
    posts = db.collection("Post").where("Username", "==", username).order_by("Date", direction=firestore.Query.DESCENDING).stream()
    posts_list = [{"id": post.id, **post.to_dict()} for post in posts]
    
    is_following = username in db.collection("User").document(user).get().to_dict().get("following", [])
    
    print(f"Profile: Rendering for {username}, current_user: {user}")
    return templates.TemplateResponse("profile.html", {
        "request": request,
        "current_user": user,
        "profile_user": user_data,
        "posts": posts_list,
        "is_following": is_following
    })

@app.post("/post", response_class=RedirectResponse)
async def create_post(request: Request, caption: str = Form(...), image: UploadFile = File(...)):
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")

    if image.content_type not in ("image/png", "image/jpeg"):
        raise HTTPException(status_code=400, detail="Only PNG or JPG allowed")

    # 1) upload…
    blob = bucket.blob(f"posts/{user}/{image.filename}")
    blob.upload_from_file(image.file, content_type=image.content_type)

    # ↓ make it publicly readable:
    blob.make_public()

    # 2) now public_url will actually work in the browser
    image_url = blob.public_url

    post_ref = db.collection("Post").document()
    post_ref.set({
        "Username": user,
        "Date": datetime.datetime.now(),
        "Caption": caption,
        "Image": image_url,
        "Comments": []
    })

    return RedirectResponse(url=f"/profile/{user}", status_code=303)
@app.post("/follow/{username}", response_class=RedirectResponse)
async def follow(request: Request, username: str):
    user = get_current_user(request)
    if not user:
        print("Follow: Unauthorized access")
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    current_user_ref = db.collection("User").document(user)
    target_user_ref = db.collection("User").document(username)
    
    current_user_ref.update({"following": firestore.ArrayUnion([username])})
    target_user_ref.update({"followers": firestore.ArrayUnion([user])})
    print(f"Follow: {user} followed {username}")
    msg = f"You are now following {username}"
    return RedirectResponse(url=f"/profile/{username}?msg={msg}", status_code=303)

@app.post("/unfollow/{username}", response_class=RedirectResponse)
async def unfollow(request: Request, username: str):
    user = get_current_user(request)
    if not user:
        print("Unfollow: Unauthorized access")
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    current_user_ref = db.collection("User").document(user)
    target_user_ref = db.collection("User").document(username)
    
    current_user_ref.update({"following": firestore.ArrayRemove([username])})
    target_user_ref.update({"followers": firestore.ArrayRemove([user])})
    msg = f"You have unfollowed {username}"
    print(f"Unfollow: {user} unfollowed {username}")
    return RedirectResponse(url=f"/profile/{username}?msg={msg}", status_code=303)

@app.get("/followers/{username}", response_class=HTMLResponse)
async def followers(request: Request, username: str):
    user = get_current_user(request)
    if not user:
        print("Followers: Unauthorized access, redirecting to /")
        return RedirectResponse(url="/")
    
    user_data = db.collection("User").document(username).get().to_dict()
    if not user_data:
        print(f"Followers: User {username} not found")
        raise HTTPException(status_code=404, detail="User not found")
    
    followers = user_data.get("followers", [])
    follower_details = [db.collection("User").document(f).get().to_dict() for f in followers]
    follower_details.sort(key=lambda x: x["created_at"], reverse=True)
    
    print(f"Followers: Rendering for {username}")
    return templates.TemplateResponse("followers.html", {
        "request": request,
        "username": username,
        "current_user": user,
        "followers": follower_details
    })

@app.get("/following/{username}", response_class=HTMLResponse)
async def following(request: Request, username: str):
    user = get_current_user(request)
    if not user:
        print("Following: Unauthorized access, redirecting to /")
        return RedirectResponse(url="/")
    
    user_data = db.collection("User").document(username).get().to_dict()
    if not user_data:
        print(f"Following: User {username} not found")
        raise HTTPException(status_code=404, detail="User not found")
    
    following = user_data.get("following", [])
    following_details = [db.collection("User").document(f).get().to_dict() for f in following]
    following_details.sort(key=lambda x: x["created_at"], reverse=True)
    
    print(f"Following: Rendering for {username}")
    return templates.TemplateResponse("following.html", {
        "request": request,
        "username": username,
        "current_user": user,
        "following": following_details
    })

@app.get("/search", response_class=HTMLResponse)
async def search(request: Request, q: Optional[str] = None):
    user = get_current_user(request)
    if not user:
        print("Search: Unauthorized access, redirecting to /")
        return RedirectResponse(url="/")
    
    results = []
    if q:
        users = db.collection("User").stream()
        results = [u.to_dict() for u in users if u.to_dict()["username"].lower().startswith(q.lower())]
    
    print(f"Search: Query: {q}, User: {user}")
    return templates.TemplateResponse("search.html", {
        "request": request,
        "query": q,
        "current_user": user,
        "results": results
    })

@app.get("/timeline", response_class=HTMLResponse)
async def timeline(request: Request):
    user = get_current_user(request)
    if not user:
        print("Timeline: Unauthorized access, redirecting to /")
        return RedirectResponse(url="/")
    
    user_data = db.collection("User").document(user).get().to_dict()
    following = user_data.get("following", []) + [user]
    
    posts = db.collection("Post").where("Username", "in", following).order_by("Date", direction=firestore.Query.DESCENDING).limit(50).stream()
    posts_list = [{"id": post.id, **post.to_dict()} for post in posts]
    
    print(f"Timeline: Rendering for {user}")
    return templates.TemplateResponse("timeline.html", {
        "request": request,
        "current_user": user,
        "posts": posts_list
    })

@app.post("/comment/{post_id}", response_class=RedirectResponse)
async def add_comment(request: Request, post_id: str, comment: str = Form(...)):
    user = get_current_user(request)
    if not user:
        print("Comment: Unauthorized access")
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    if len(comment) > 200:
        print("Comment: Comment too long")
        raise HTTPException(status_code=400, detail="Comment exceeds 200 characters")
    
    post_ref = db.collection("Post").document(post_id)
    post_ref.update({
        "Comments": firestore.ArrayUnion([{
            "username": user,
            "comment": comment,
            "date": datetime.datetime.now()
        }])
    })
    print(f"Comment: Added by {user} on post {post_id}")
    post = post_ref.get().to_dict()
    return RedirectResponse(url=f"/profile/{post['Username']}", status_code=303)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)