"""
LLM Code Deployment - Student API
Handles Build and Revise phases
"""

import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()
import json
import base64
import subprocess
import tempfile
import shutil
import requests
from datetime import datetime
from flask import Flask, request, jsonify
from openai import OpenAI
import hashlib

app = Flask(__name__)

# Configuration
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
AIPIPE_TOKEN = os.getenv("AIPIPE_TOKEN")
STUDENT_SECRET = os.getenv("STUDENT_SECRET", "my-secret-key")  # Set via env var
GITHUB_USERNAME = os.getenv("GITHUB_USERNAME")

# Initialize OpenAI client pointing to aipipe
client = OpenAI(
    api_key=AIPIPE_TOKEN,
    base_url="https://aipipe.org/openai/v1"
)

# Store request state for retry logic
request_state = {}


def verify_secret(secret):
    """Verify the request secret matches student's secret"""
    return secret == STUDENT_SECRET


def generate_app_code(brief, checks, attachments):
    """Use Claude to generate minimal HTML/CSS/JS app"""
    
    attachments_info = "\n".join(
        [f"- {att['name']}: {att['url'][:100]}..." for att in attachments]
    )
    
    prompt = f"""Generate a minimal, complete HTML5 application that meets these requirements:

Brief: {brief}

Evaluation checks (must pass all):
{chr(10).join([f"- {check}" for check in checks])}

Attachments provided:
{attachments_info}

Create a COMPLETE, SELF-CONTAINED HTML file with:
1. HTML structure
2. Inline CSS styling
3. Inline JavaScript that handles all functionality
4. All logic to fetch/process attachments and pass checks

Return ONLY the complete HTML code, nothing else. Start with <!DOCTYPE html>"""

    message = client.chat.completions.create(
        model="gpt-4o-mini",
        max_tokens=4096,
        messages=[
            {
                "role": "user",
                "content": prompt
            }
        ]
    )
    
    return message.choices[0].message.content


def create_github_repo(task_id, html_content, readme_content):
    """Create GitHub repo and push code"""
    
    repo_name = f"task-{task_id}"
    repo_url = f"https://github.com/{GITHUB_USERNAME}/{repo_name}"
    api_url = f"https://api.github.com/user/repos"
    
    headers = {
        "Authorization": f"token {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json"
    }
    
    # Create repo
    repo_data = {
        "name": repo_name,
        "description": f"Generated app for task {task_id}",
        "private": False,
        "auto_init": False
    }
    
    resp = requests.post(api_url, json=repo_data, headers=headers)
    if resp.status_code not in [201, 422]:  # 422 = already exists
        raise Exception(f"Failed to create repo: {resp.text}")
    
    # Clone/init repo locally
    with tempfile.TemporaryDirectory() as tmpdir:
        repo_path = os.path.join(tmpdir, repo_name)
        os.makedirs(repo_path)
        
        # Initialize git repo
        subprocess.run(["git", "init"], cwd=repo_path, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "student@example.com"], 
                      cwd=repo_path, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Student"], 
                      cwd=repo_path, check=True, capture_output=True)
        
        # Create files
        with open(os.path.join(repo_path, "index.html"), "w") as f:
            f.write(html_content)
        
        with open(os.path.join(repo_path, "README.md"), "w") as f:
            f.write(readme_content)
        
        # MIT License
        with open(os.path.join(repo_path, "LICENSE"), "w") as f:
            f.write("""MIT License

Copyright (c) 2025 Student

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.""")
        
        # Git operations
        subprocess.run(["git", "add", "."], cwd=repo_path, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "Initial commit"], 
                      cwd=repo_path, check=True, capture_output=True)
        
        # Add remote and push
        remote_url = f"https://{GITHUB_USERNAME}:{GITHUB_TOKEN}@github.com/{GITHUB_USERNAME}/{repo_name}.git"
        subprocess.run(["git", "remote", "add", "origin", remote_url], 
                      cwd=repo_path, check=True, capture_output=True)
        subprocess.run(["git", "branch", "-M", "main"], 
                      cwd=repo_path, check=True, capture_output=True)
        subprocess.run(["git", "push", "-u", "origin", "main"], 
                      cwd=repo_path, check=True, capture_output=True)
        
        # Get commit SHA
        result = subprocess.run(["git", "rev-parse", "HEAD"], 
                              cwd=repo_path, check=True, capture_output=True, text=True)
        commit_sha = result.stdout.strip()
    
    # Enable GitHub Pages
    pages_data = {
        "source": {
            "branch": "main",
            "path": "/"
        }
    }
    
    pages_url = f"https://api.github.com/repos/{GITHUB_USERNAME}/{repo_name}/pages"
    requests.post(pages_url, json=pages_data, headers=headers)
    
    return {
        "repo_url": repo_url,
        "commit_sha": commit_sha,
        "pages_url": f"https://{GITHUB_USERNAME}.github.io/{repo_name}/"
    }


def generate_readme(brief, checks):
    """Generate professional README.md"""
    
    checks_md = "\n".join([f"- {check}" for check in checks])
    
    readme = f"""# Task Application

## Overview
{brief}

## Setup
1. Clone this repository
2. Open `index.html` in a modern web browser
3. No dependencies or build steps required

## Usage
Simply open the application in your browser and follow the on-screen instructions.

## Evaluation Checks
This application meets the following requirements:

{checks_md}

## Code Explanation
The application is a single-page HTML5 application with:
- **HTML Structure**: Semantic markup for accessibility
- **Styling**: Responsive CSS for desktop and mobile
- **JavaScript**: Vanilla JS for all interactive functionality

## Technologies
- HTML5
- CSS3
- JavaScript (ES6+)

## License
MIT License - See LICENSE file for details
"""
    
    return readme


def notify_evaluation(email, task_id, round_num, nonce, repo_info, evaluation_url):
    """Send notification to evaluation system with retry logic"""
    
    payload = {
        "email": email,
        "task": task_id,
        "round": round_num,
        "nonce": nonce,
        "repo_url": repo_info["repo_url"],
        "commit_sha": repo_info["commit_sha"],
        "pages_url": repo_info["pages_url"],
    }
    
    # Retry logic: 1, 2, 4, 8 seconds
    delays = [1, 2, 4, 8]
    
    for attempt, delay in enumerate(delays):
        try:
            resp = requests.post(
                evaluation_url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=10
            )
            if resp.status_code == 200:
                return True
        except Exception as e:
            print(f"Attempt {attempt + 1} failed: {e}")
        
        if attempt < len(delays) - 1:
            import time
            time.sleep(delay)
    
    return False


@app.route("/api/build", methods=["POST"])
def build():
    """Handle Build phase requests"""
    
    try:
        data = request.get_json()
        
        # Verify secret
        if not verify_secret(data.get("secret")):
            return jsonify({"error": "Invalid secret"}), 400
        
        email = data["email"]
        task_id = data["task"]
        round_num = data["round"]
        nonce = data["nonce"]
        brief = data["brief"]
        checks = data["checks"]
        attachments = data.get("attachments", [])
        evaluation_url = data["evaluation_url"]
        
        print(f"[{datetime.now()}] Processing {task_id} round {round_num}")
        
        # Generate app code
        print("Generating app code...")
        html_code = generate_app_code(brief, checks, attachments)
        
        # Generate README
        readme = generate_readme(brief, checks)
        
        # Create GitHub repo and push
        print("Creating GitHub repo...")
        repo_info = create_github_repo(task_id, html_code, readme)
        
        # Notify evaluation system
        print("Notifying evaluation system...")
        notify_evaluation(email, task_id, round_num, nonce, repo_info, evaluation_url)
        
        return jsonify({"status": "success", "repo_url": repo_info["repo_url"]}), 200
    
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/revise", methods=["POST"])
def revise():
    """Handle Revise phase requests (Round 2+)"""
    
    try:
        data = request.get_json()
        
        # Verify secret
        if not verify_secret(data.get("secret")):
            return jsonify({"error": "Invalid secret"}), 400
        
        email = data["email"]
        task_id = data["task"]
        round_num = data["round"]
        nonce = data["nonce"]
        brief = data["brief"]
        checks = data["checks"]
        attachments = data.get("attachments", [])
        evaluation_url = data["evaluation_url"]
        
        print(f"[{datetime.now()}] Revising {task_id} round {round_num}")
        
        # Generate updated app code based on brief
        print("Generating updated app code...")
        html_code = generate_app_code(brief, checks, attachments)
        
        # Generate updated README
        readme = generate_readme(brief, checks)
        
        # Update GitHub repo
        print("Updating GitHub repo...")
        repo_info = create_github_repo(task_id, html_code, readme)
        
        # Notify evaluation system
        print("Notifying evaluation system...")
        notify_evaluation(email, task_id, round_num, nonce, repo_info, evaluation_url)
        
        return jsonify({"status": "success", "repo_url": repo_info["repo_url"]}), 200
    
    except Exception as e:
        print(f"Error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/health", methods=["GET"])
def health():
    """Health check endpoint"""
    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    if not GITHUB_TOKEN or not GITHUB_USERNAME:
        print("ERROR: Set GITHUB_TOKEN and GITHUB_USERNAME environment variables")
        exit(1)
    
    app.run(debug=True, port=8000)