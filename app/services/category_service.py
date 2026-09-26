# app/services/category.py
import re
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_
from sqlalchemy.orm import selectinload
from app.core.logging import my_logger
from app.models.category import Category
from app.exceptions.base import ConflictException, NotFoundException
from app.schemas.category import CategoryCreate, CategoryResponse, CategoryUpdate

# Get a logger for this file
logger = my_logger(__name__)


async def create_category(db: AsyncSession, dto: CategoryCreate) -> CategoryResponse:
    """
    Creates a new category.
    If dto.slug is None or empty, generates it automatically from dto.name.
    """
    # 1. Fallback to dto.name if dto.slug is None, empty, or whitespace
    raw_slug = dto.slug if (dto.slug and dto.slug.strip()) else dto.name
    final_slug = slugify(raw_slug)

    # 2. Check for name and slug uniqueness
    existing = await db.execute(
        select(Category).where(
            (Category.name == dto.name) | (Category.slug == final_slug)
        )
    )
    conflicts = existing.scalars().all()
    for item in conflicts:
        if item.name == dto.name:
            raise ConflictException(f"Category with name '{dto.name}' already exists")
        if item.slug == final_slug:
            raise ConflictException(f"Category with slug '{final_slug}' already exists")

    # 3. Validate parent if present
    if dto.parent_id is not None:
        parent = await db.get(Category, dto.parent_id)
        if not parent:
            raise NotFoundException(
                f"Parent category not found with ID: {dto.parent_id}"
            )

    # 4. Instantiate Category using final_slug
    category = Category(
        name=dto.name,
        description=dto.description,
        parent_id=dto.parent_id,
        slug=final_slug,  # 👈 Always uses the generated final_slug
    )

    db.add(category)
    await db.commit()

    # 5. Eager-load subcategories to return full response
    result = await db.execute(
        select(Category)
        .options(selectinload(Category.subcategories))
        .where(Category.id == category.id)
    )
    created = result.scalar_one()

    return CategoryResponse.model_validate(created, from_attributes=True)


async def update_category(
    db: AsyncSession, category_id: int, dto: CategoryUpdate
) -> CategoryResponse:
    """
    Updates an existing category.
    Updates the slug ONLY if the name changes (slug is generated from the new name).
    """
    category = await db.get(Category, category_id)
    if not category:
        raise NotFoundException(f"Category not found with ID: {category_id}")

    # 1. Determine if the name is actually changing
    new_name = (
        dto.name.strip() if (dto.name and dto.name.strip() != category.name) else None
    )
    new_slug = slugify(new_name) if new_name else None

    # 2. Check for conflicts with existing categories (excluding current category_id)
    conditions = []
    if new_name:
        conditions.append(Category.name == new_name)
    if new_slug:
        conditions.append(Category.slug == new_slug)

    if conditions:
        existing_check = await db.execute(
            select(Category).where(Category.id != category_id, or_(*conditions))
        )
        conflicts = existing_check.scalars().all()
        for item in conflicts:
            if new_name and item.name == new_name:
                raise ConflictException(
                    f"Category with name '{new_name}' already exists"
                )
            if new_slug and item.slug == new_slug:
                raise ConflictException(
                    f"Category with slug '{new_slug}' already exists"
                )

    # 3. Apply updates
    if new_name:
        category.name = new_name
        category.slug = new_slug  # Slug automatically synced with new name

    if dto.description is not None:
        category.description = dto.description

    if dto.parent_id is not None:
        if dto.parent_id == category_id:
            raise ConflictException("A category cannot be its own parent")
        parent = await db.get(Category, dto.parent_id)
        if not parent:
            raise NotFoundException(
                f"Parent category not found with ID: {dto.parent_id}"
            )
        category.parent_id = dto.parent_id

    db.add(category)
    await db.commit()

    # 4. Re-fetch with eager-loaded subcategories
    result = await db.execute(
        select(Category)
        .options(selectinload(Category.subcategories))
        .where(Category.id == category_id)
    )
    updated = result.scalar_one()

    return CategoryResponse.model_validate(updated, from_attributes=True)


async def get_category_by_id_or_slug(
    db: AsyncSession, id_or_slug: str
) -> CategoryResponse:
    """
    Retrieves a single category by numeric ID or string slug along with its subcategories.
    """
    # Check if the parameter is a numeric string (ID) or slug string
    if id_or_slug.isdigit():
        condition = Category.id == int(id_or_slug)
    else:
        condition = Category.slug == id_or_slug

    result = await db.execute(
        select(Category)
        .options(
            selectinload(Category.courses),
            selectinload(Category.subcategories)
            .selectinload(Category.subcategories)
            .selectinload(Category.courses),
        )
        .where(condition)
    )
    category = result.scalar_one_or_none()

    if not category:
        raise NotFoundException(f"Category not found with identifier: {id_or_slug}")

    return CategoryResponse.model_validate(category, from_attributes=True)


async def get_all_categories(db: AsyncSession) -> list[CategoryResponse]:
    """
    Fetches all root and subcategories in the platform.
    """
    result = await db.execute(
        select(Category)
        .options(
            selectinload(Category.courses),
            selectinload(Category.subcategories)
            .selectinload(Category.courses))
    )
    categories = result.scalars().all()
    return [
        CategoryResponse.model_validate(c, from_attributes=True) for c in categories
    ]


async def get_leaf_categories(db: AsyncSession) -> list[CategoryResponse]:
    """
    Finds all categories that have no subcategories (Leaf nodes).
    Eagerly loads subcategories to prevent async lazy loading errors in Pydantic.
    """
    result = await db.execute(
        select(Category)
        .options(
            selectinload(Category.courses),
            selectinload(Category.subcategories))
        .where(~Category.subcategories.any())
    )
    categories = result.scalars().all()
    return [
        CategoryResponse.model_validate(c, from_attributes=True) for c in categories
    ]


async def delete_category(db: AsyncSession, identifier: str) -> None:
    """
    Deletes a category by numeric ID (e.g., '5') or slug (e.g., 'web-development').
    """
    # 1. Determine whether to search by ID or Slug
    if identifier.isdigit():
        filter_condition = Category.id == int(identifier)
    else:
        filter_condition = Category.slug == identifier

    # 2. Fetch the category
    stmt = select(Category).where(filter_condition)
    res = await db.execute(stmt)
    category = res.scalar_one_or_none()

    if not category:
        raise NotFoundException(f"Category not found with identifier: {identifier}")

    # 3. Delete and commit
    await db.delete(category)
    await db.commit()


async def get_parent_category_ids_with_subcategories(
    db: AsyncSession, parent_category_id: int
) -> list[int]:
    """
    Recursively extracts the parent category ID along with all child subcategory IDs.
    Returns a clean list of primitive integers for course filtering queries.
    """
    result = await db.execute(
        select(Category)
        .options(selectinload(Category.subcategories))
        .where(Category.id == parent_category_id)
    )
    parent_category = result.scalar_one_or_none()

    if not parent_category:
        raise NotFoundException(
            f"Parent category not found with ID: {parent_category_id}"
        )

    all_ids: list[int] = [parent_category.id]
    await _find_child_ids_recursive(db, parent_category, all_ids)
    return all_ids


async def _find_child_ids_recursive(
    db: AsyncSession, category: Category, id_list: list[int]
) -> None:
    """
    Internal recursive helper function to traverse subcategory trees.
    """
    result = await db.execute(
        select(Category)
        .options(selectinload(Category.subcategories))
        .where(Category.id == category.id)
    )
    loaded_cat = result.scalar_one()

    for subcat in loaded_cat.subcategories:
        id_list.append(subcat.id)
        await _find_child_ids_recursive(db, subcat, id_list)





def slugify(text: str) -> str:
    """Converts a string to a lowercased, dash-separated URL slug."""
    # Convert to lowercase
    text = text.lower().strip()
    # Replace non-alphanumeric characters with dashes
    text = re.sub(r"[^\w\s-]", "", text)
    # Replace whitespace and repeated dashes with a single dash
    return re.sub(r"[-\s]+", "-", text).strip("-")
