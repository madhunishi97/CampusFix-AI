CampusFix AI – Intelligent Campus Issue Manager

Smarter Campus. Better Experience

CampusFix AI is a web-based campus issue management system designed to help students submit complaints and enable administrators to track, manage, and resolve campus issues efficiently.

Features

-Complaint Submission:Students can report campus issues through a simple form.
- Keyword-Based Classification:Automatically suggests an issue category using keyword-scoring rules.
- Complaint Tracking:Students can track complaint status using a unique complaint ID.
- Admin Dashboard:Staff can view complaints, monitor statistics, and update complaint statuses.
- Status Management:Track complaints through Pending, In Progress, and Resolved stages.
- Input Validation:Validates submitted complaint information.

Technology Stack

- Python
- Flask
- SQLite
- HTML
- CSS
- JavaScript

How It Works

1. Student submits a campus complaint.
2. The system generates a unique complaint ID.
3. A keyword-based classifier suggests an issue category.
4. The complaint is stored in the SQLite database.
5. Students track the complaint using their ID.
6. Admins review complaints and update their status.

Installation and Setup

Clone the repository:

```bash
git clone https://github.com/madhunishi97/CampusFix-AI.git
cd CampusFix-AI
```

Install dependencies:

```bash
py -m pip install -r requirements.txt
```

Run the application:

```bash
py app.py
```

Open your browser and visit:

```text
http://127.0.0.1:5001/
```

Admin Configuration

Set these environment variables before running the application:

- `CAMPUSFIX_ADMIN_USERNAME`
- `CAMPUSFIX_ADMIN_PASSWORD`
- `CAMPUSFIX_SECRET_KEY`

Use private, unique credentials. Never commit secrets to GitHub.

Testing

Run the test suite:

```bash
py -m unittest
```

Project Note

The current classification system uses keyword-scoring rules. It is not a trained machine-learning model.

Future Enhancements

- Multilingual complaint submission
- Email notifications
- Advanced analytics
- Trained machine-learning classification
- Improved complaint prioritization

Project Information

Project:CampusFix AI  
Category:Student Life & Learning  
Repository: https://github.com/madhunishi97/CampusFix-AI

