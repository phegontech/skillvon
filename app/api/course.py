# app/api/course.py
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import get_current_user, require_role
from app.models.user import User
from app.enums.enum import CourseStatus, UserRole
from app.schemas.base import ApiResponse
from app.schemas.course import (
    CourseCloneDto,
    CourseCreate,
    CourseSummaryResponse,
    CourseUpdate,
    CourseDetailResponse,
)
from app.services import course_service
from app.db.database import get_db
from app.services.upload_progress_store import progress_store

router = APIRouter(prefix="/courses", tags=["Courses"])


@router.post("", status_code=status.HTTP_200_OK)
async def create_course(
    dto: CourseCreate,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[CourseSummaryResponse]:
    data = await course_service.create_course(db, dto, instructor)
    return ApiResponse(
        status=status.HTTP_200_OK, message="Course created successfully", data=data
    )

@router.post("/clone/{course_id}", status_code=status.HTTP_201_CREATED)
async def clone_course(
    course_id: int,
    dto: CourseCloneDto,  # Contains new_title and new_slug
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[CourseSummaryResponse]:
    """Clones an existing course, its sections, and its lectures while sharing R2 video assets."""
    cloned_course = await course_service.clone_course(
        db=db, source_course_id=course_id, instructor=instructor, dto=dto
    )
    return ApiResponse(
        status=status.HTTP_201_CREATED,
        message="Course cloned successfully with shared media assets.",
        data=CourseSummaryResponse.model_validate(cloned_course, from_attributes=True),
    )


@router.put("", status_code=status.HTTP_200_OK)
async def update_course(
    dto: CourseUpdate,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[CourseSummaryResponse]:
    data = await course_service.update_course(db, dto.id, dto, instructor)
    return ApiResponse(
        status=status.HTTP_200_OK, message="Course updated successfully", data=data
    )


@router.post("/cover", status_code=status.HTTP_200_OK)
async def upload_course_cover_picture(
    courseId: int = Form(...),  # Now expects course_id inside form-data
    imageFile: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[str]:
    url = await course_service.upload_course_cover(db, courseId, imageFile, instructor)
    return ApiResponse(
        status=status.HTTP_200_OK, message="Cover uploaded successfully", data=url
    )


@router.get("/popular", status_code=status.HTTP_200_OK)
async def get_popular_courses(
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[CourseSummaryResponse]]:
    data = await course_service.get_popular_courses(db)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Popular courses fetched successfully",
        data=data,
    )


@router.get("/instructor", status_code=status.HTTP_200_OK)
async def get_my_courses_for_instructors(
    search: str | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(100, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[list[CourseSummaryResponse]]:
    data, total = await course_service.get_instructor_courses(
        db, instructor, search, page, size
    )
    return ApiResponse(
        status=status.HTTP_200_OK, message="Instructor courses retrieved", data=data
    )


@router.get("/{identifier}", status_code=status.HTTP_200_OK)
async def get_course_by_slug(
    identifier: str,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CourseDetailResponse]:
    """
    Retrieve course details by numeric ID (e.g., '5') or slug (e.g., 'vue-3-mastery').
    """
    data = await course_service.get_course_by_id_or_slug(db, identifier)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Course retrieved successfully",
        data=data,
    )


@router.get("/learn/{identifier}", status_code=status.HTTP_200_OK)
async def get_course_learning_by_id_or_slug(
    identifier: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[CourseDetailResponse]:
    """
    Retrieves course learning details for enrolled users only.
    """
    data = await course_service.get_course_learning_by_id_or_slug_for_enrolled_users(
        db, identifier, current_user.id
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Course retrieved successfully",
        data=data,
    )


@router.get("", status_code=status.HTTP_200_OK)
async def search_and_get_all_courses(
    search: str | None = Query(None),
    category: str | None = Query(None, alias="category"),
    status_filter: CourseStatus | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    size: int = Query(100, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[CourseSummaryResponse]]:
    data, total = await course_service.search_and_get_all_courses(
        db=db,
        search=search,
        category_identifier=category,
        status=status_filter,
        page=page,
        size=size,
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Courses retrieved successfully",
        data=data,
    )


@router.delete("/{course_id}", status_code=status.HTTP_200_OK)
async def delete_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    await course_service.delete_course(db, course_id, current_user)
    return ApiResponse(status=status.HTTP_200_OK, message="Course deleted successfully")


@router.post("/submit", status_code=status.HTTP_200_OK)
async def submit_course_for_review(
    course_id: int = Query(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    await course_service.submit_course_for_review(
        db, course_id, current_user, background_tasks
    )
    return ApiResponse(status=status.HTTP_200_OK, message="Course submitted for review")


@router.post("/approve", status_code=status.HTTP_200_OK)
async def approve_course(
    course_id: int = Query(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[None]:
    await course_service.approve_course(db, course_id, background_tasks)
    return ApiResponse(status=status.HTTP_200_OK, message="Course approved and live")


@router.post("/change", status_code=status.HTTP_200_OK)
async def request_changes(
    course_id: int = Query(...),
    feedback: str = Query(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[None]:
    await course_service.request_changes(db, course_id, feedback, background_tasks)
    return ApiResponse(
        status=status.HTTP_200_OK, message="Changes requested successfully"
    )


@router.post("/promotional-async", status_code=status.HTTP_200_OK)
async def upload_course_promotional_video_async(
    courseId: int = Form(...),
    videoFile: UploadFile = File(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
):
    """
    Validates ownership, buffers the promotional video chunks, kicks off
    background transcoding/R2 upload, and returns 200 OK instantly.
    """
    try:
        await course_service.queue_promotional_video_upload(
            db=db,
            current_user=instructor,
            course_id=courseId,
            file=videoFile,
            background_tasks=background_tasks,
        )
        return {
            "status": "success",
            "message": "Promotional video upload started in the background.",
            "course_id": courseId,
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/promotional-status/{course_id}", status_code=status.HTTP_200_OK)
async def get_promotional_upload_status(
    course_id: int,
):
    """
    Lightweight endpoint polled every 10 seconds by Nuxt
    to track promotional video upload and transcoding progress.
    """
    return await progress_store.get(f"promo-{course_id}")
