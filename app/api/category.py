# app/api/category.py
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.base import ApiResponse
from app.schemas.category import CategoryCreate, CategoryResponse, CategoryUpdate
from app.services import category_service as category_service
from app.db.database import get_db

router = APIRouter(prefix="/categories", tags=["Categories"])


@router.post("", status_code=status.HTTP_200_OK)
async def create_category(
    dto: CategoryCreate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[CategoryResponse]:
    """
    Creates a new category or subcategory (Admin only).
    """
    data = await category_service.create_category(db, dto)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Category created successfully",
        data=data,
    )


@router.put("", status_code=status.HTTP_200_OK)
async def update_category(
    dto: CategoryUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[CategoryResponse]:
    """
    Updates an existing category by ID (Admin only).
    """
    data = await category_service.update_category(db=db, category_id=dto.id, dto=dto)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Category updated successfully",
        data=data,
    )


# means categories without a sub category
@router.get("/leaf", status_code=status.HTTP_200_OK)
async def get_leaf_categories(
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[CategoryResponse]]:
    """
    Retrieves all leaf categories that have no subcategories (Public access).
    """
    data = await category_service.get_leaf_categories(db)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Leaf categories retrieved successfully",
        data=data,
    )


@router.get("/{id_or_slug}", status_code=status.HTTP_200_OK)
async def get_category_by_id_or_slug(
    id_or_slug: str,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CategoryResponse]:
    """
    Retrieves a single category by ID or slug along with its subcategories (Public access).
    """
    data = await category_service.get_category_by_id_or_slug(db, id_or_slug)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Category retrieved successfully",
        data=data,
    )


@router.get("", status_code=status.HTTP_200_OK)
async def get_all_categories(
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[CategoryResponse]]:
    """
    Retrieves all categories in the system (Public access).
    """
    data = await category_service.get_all_categories(db)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Categories retrieved successfully",
        data=data,
    )


@router.delete("/{identifier}", status_code=status.HTTP_200_OK)
async def delete_category_by_id_or_slug(
    identifier: str,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[None]:
    """
    Deletes a category by ID or Slug (Admin only).
    """
    await category_service.delete_category(db, identifier)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Category deleted successfully",
    )
