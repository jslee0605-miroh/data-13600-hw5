"""
views.py — HTTP request handlers for AttendanceChimp.

Each view corresponds to one URL endpoint.  Views receive an HTTP request,
interact with the database via models.py, and return an HTTP response.
"""

from django.shortcuts import render, redirect
from django.http import (HttpResponse, HttpResponseForbidden,
                         HttpResponseBadRequest, JsonResponse)
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.models import User
from django.contrib.auth import authenticate, login
from datetime import datetime
import zoneinfo
import json
import io
import secrets
import string

from .models import (InstructorProfile, StudentProfile, Course, Enrollment,
                     Lecture, QRCodeUpload, decodeQR, is_instructor, is_student,
                     getUploadsForCourse)

CDT = zoneinfo.ZoneInfo("America/Chicago")


# ---------------------------------------------------------------------------
# HW2 — time, sum 
# ---------------------------------------------------------------------------

@csrf_exempt
def time_view(request):
    """Return the current Chicago time as HH:MM."""
    if request.method != "GET":
        return HttpResponse("Error: only GET is allowed", status=405)
    now = datetime.now().astimezone(CDT)
    return HttpResponse(now.strftime("%H:%M"))


@csrf_exempt
def sum_view(request):
    """Return the sum of query parameters n1 and n2."""
    if request.method != "GET":
        return HttpResponse("Error: only GET is allowed", status=405)
    try:
        n1 = float(request.GET['n1'])
        n2 = float(request.GET['n2'])
    except (KeyError, ValueError):
        return HttpResponse("Error: provide numeric n1 and n2", status=400)
    result = n1 + n2
    if result == int(result):
        return HttpResponse(str(int(result)))
    return HttpResponse(str(result))


# ---------------------------------------------------------------------------
# HW4  — index, user creation
# ---------------------------------------------------------------------------

def new(request):
    """Render the sign-up form (GET only)."""
    if request.method != "GET":
        return HttpResponse("Error: only GET is allowed", status=405)
    return render(request, 'app/new.html')

def index(request):
    """Render the home page (index.html)."""
    now = datetime.now().astimezone(CDT)
    context = {
        'current_time': now.strftime("%H:%M"),
        'user': request.user,
    }
    return render(request, 'app/index.html', context)

@csrf_exempt
def createUser(request):
    """Create a new student or instructor user (POST only)."""
    if request.method != "POST":
        return HttpResponse("Error: only POST is allowed", status=405)
    try:
        user_name = request.POST['user_name']
        password = request.POST['password']
        email = request.POST['email']
        is_student_flag = request.POST.get('is_student', '1')
    except KeyError:
        return HttpResponse("Error: missing required fields", status=400)

    if User.objects.filter(email=email).exists():
        return HttpResponse("Error: email already in use", status=400)
    if User.objects.filter(username=user_name).exists():
        return HttpResponse("Error: user name already in use", status=400)

    user = User.objects.create_user(username=user_name, password=password,
                                    email=email)
    if str(is_student_flag) in ('1', 'true', 'True', 'on'):
        StudentProfile.objects.create(user=user)
    else:
        InstructorProfile.objects.create(user=user)

    user = authenticate(username=user_name, password=password)
    if user is not None:
        login(request, user)
    return HttpResponse("User created successfully", status=200)

def new_course(request):
    if request.method == "GET":
        return render(request, 'app/new_course.html')
    return HttpResponse("Error: use a GET request to access create course page.", status=405)

@csrf_exempt
def createCourse(request):
    if request.method != "POST":
        return HttpResponse("Error: only POST is allowed", status=405)
    if not is_instructor(request.user):
        return HttpResponse("Error: only instructors can create courses", status=401)
    try:
        course_name = request.POST['course-name']
        start_time = request.POST['start-time']
        end_time = request.POST['end-time']
        DAYS = ['mon', 'tue', 'wed', 'thu', 'fri']
        days = {f"day_{day}": f"day-{day}" in request.POST for day in DAYS}
    except KeyError:
        return HttpResponse("Error: missing required fields", status=400)

    if Course.objects.filter(name=course_name).exists():
        return HttpResponse("Error: course name already in use", status=400)

    course = Course.objects.create(
        name = course_name, 
        instructor = request.user,
        start_time = start_time,
        end_time = end_time,
        **days,
    )

    return HttpResponse(f"Course '{course_name}' created successfully", status=200)
    

def new_lecture(request):
    if request.method != "GET":
        return HttpResponse("Error: use a GET request to access create lecture page.", status=405)
    courses = request.user.courses_taught.all() if is_instructor(request.user) else []
    return render(request, 'app/new_lecture.html', {'courses': courses})

@csrf_exempt
def createLecture(request):
    if request.method != "POST":
        return HttpResponse("Error: only POST is allowed", status=405)
    if not is_instructor(request.user):
        return HttpResponse("Error: only instructors can create lectures", status=401)
    course = Course.objects.filter(name=request.POST.get('choice'), instructor=request.user).first()
    if course is None:
        return HttpResponse("Error: course not found or not taught by you", status=404)
    if request.POST.get('qrdata'):
        Lecture.objects.create(course=course, qr_code_data=request.POST.get('qrdata'))
    else:
        Lecture.objects.create(course=course, qr_code_data=''.join(secrets.choice(string.ascii_letters + string.digits + string.punctuation) for _ in range(16)))
    return HttpResponse(f"Lecture for course '{course.name}' created successfully", status=200)

def new_qr_upload(request):
    if request.method == "GET":
        return render(request, 'app/new_qr_upload.html')
    return HttpResponse("Error: use a GET request to access create QR code upload page.", status=405)

@csrf_exempt
def createQRCodeUpload(request):
    if request.method != "POST":
        return HttpResponse("Error: only POST is allowed", status=405)
    if not is_student(request.user):
        return HttpResponse("Error: only students can upload QR codes", status=401)
    image = request.FILES.get('imageUpload')
    decoded_data = decodeQR(image)
    lecture = Lecture.objects.filter(qr_code_data=decoded_data).first() if decoded_data else None
    QRCodeUpload.objects.create(student=request.user, decoded_data=decoded_data or '', is_valid=lecture is not None, lecture=lecture, image=image)
    if lecture is None:
        return JsonResponse({"error": "Invalid QR code"}, status=400)
    return JsonResponse({"status": "ok"}, status=200)

def dumpUploads(request):
    if request.method != "GET":
        return HttpResponse("Error: only GET is allowed", status=405)
    if not is_instructor(request.user):
        return HttpResponse("Error: only instructors can view uploads", status=401)
    data = [
        {
            "username": upload.student.username,
            "upload_time": upload.uploaded_at.astimezone(CDT).strftime("%Y-%m-%d %H:%M:%S"),
        }
        for upload in QRCodeUpload.objects.select_related('student').order_by('uploaded_at')
    ]
    return JsonResponse(data, safe=False)

def getUploads(request):
    if request.method != "GET":
        return HttpResponse("Error: only GET is allowed", status = 405)
    if not is_instructor(request.user):
        return HttpResponse("Error: only instructors are authenticated to view uploads", status = 401)
    course = request.GET.get('course')
    if not course:
        return JsonResponse({"error": "Missing course parameter"}, status = 400)
    
    uploads = getUploadsForCourse(course)
    data = []
    for upload in uploads:
        data.append({
            "username": upload.student.username,
            "upload_time": upload.uploaded_at.astimezone(CDT).strftime("%Y-%m-%d %H:%M:%S"),
        })
    
    return JsonResponse(data, safe=False)