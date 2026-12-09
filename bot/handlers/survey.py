"""So'rovnoma: viloyat, universitet, yosh.

Anketada username'dan keyin, chekdan oldin so'raladi; avval ro'yxatdan o'tganlarga
esa rassilkadagi «So'rovnomadan o'tish» tugmasi orqali.

Holat FSM'da emas, bazada: keyingi savol — birinchi bo'sh maydon (region → university → age).
Shu sabab tugmalar bot qayta ishga tushganidan keyin ham ishlaydi. Faqat «Boshqa universitet»
matni FSM holatida kutiladi; u yo'qolsa, tugmani qayta bosish kifoya.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from .. import card
from .. import keyboards as kb
from .. import sync
from .. import texts as t
from ..db import ST_FORM, ST_RECEIPT_WAIT

router = Router(name="survey")

REGIONS = [
    "Toshkent shahri", "Toshkent viloyati", "Andijon", "Buxoro", "Farg‘ona", "Jizzax",
    "Xorazm", "Namangan", "Navoiy", "Qashqadaryo", "Qoraqalpog‘iston", "Samarqand",
    "Sirdaryo", "Surxondaryo",
]
UNIVERSITIES = [
    "TATU", "Inha", "Amity", "Bucheon", "Webster", "Westminster",
    # so'rovnoma natijalari bo'yicha qo'shildi — faqat oxiriga (eski tugmalar indekslari o'zgarmasin)
    "PDP", "TDIU", "TDTU", "O‘qimayman", "Maktab o‘quvchisi",
]
OTHER_UNIVERSITY = "Boshqa universitet"
AGES = ["18 yoshgacha", "18–22", "23–27", "28–34", "35+"]

FIELDS = ("region", "university", "age")
ITEMS = {"region": REGIONS, "university": UNIVERSITIES, "age": AGES}
ICONS = {"region": "📍", "university": "🎓", "age": "🎂"}
QUESTIONS = {
    "region": "📍 Qaysi <b>viloyatdansiz</b>?",
    "university": "🎓 Qaysi <b>universitetda</b> o‘qiysiz?",
    "age": "🎂 <b>Yoshingiz</b> nechada?",
}
ASK_UNI_OTHER = "✍️ Universitet nomini yozing:"
ERR_UNI_OTHER = "❗️ Universitet nomini to‘g‘ri yozing (2–100 belgi)."
ERR_BUTTONS = "❗️ Iltimos, yuqoridagi tugmalardan birini tanlang 👆"
DONE = "Rahmat! Javoblaringiz qabul qilindi 🙌"
ALREADY = "Siz so‘rovnomadan allaqachon o‘tgansiz. Rahmat! 🙌"


class Survey(StatesGroup):
    university_other = State()


def _kb(field: str) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for i, name in enumerate(ITEMS[field]):
        b.button(text=name, callback_data=f"rsv:{field}:{i}")
    b.adjust(3 if field == "age" else 2)
    if field == "university":
        b.row(*InlineKeyboardBuilder().button(
            text=f"✍️ {OTHER_UNIVERSITY}", callback_data="rsv:university:other").buttons)
    return b.as_markup()


def survey_start_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.button(text="📝 So‘rovnomadan o‘tish", callback_data="survey:start")
    return b.as_markup()


def next_field(user: dict) -> str | None:
    return next((f for f in FIELDS if not user.get(f)), None)


async def to_receipt(message: Message, state: FSMContext, user: dict, db, sheets, bot, config) -> None:
    """Anketa tugadi — chek bosqichiga (avval username saqlangach shu yerda edi)."""
    user = await db.update(user["user_id"], status=ST_RECEIPT_WAIT)
    sync.push(db, sheets, user)
    card.refresh(bot, db, config, user)
    await state.clear()
    await message.answer(t.summary(user))
    await message.answer(t.PROJECT_SELECT, reply_markup=kb.receipt_kb(config.irshod_url))


async def continue_form(message: Message, state: FSMContext, user: dict, db, sheets, bot, config) -> None:
    """Anketada: keyingi bo'sh savol yoki — hammasi bor bo'lsa — chek."""
    field = next_field(user)
    if field:
        await state.clear()
        await message.answer(QUESTIONS[field], reply_markup=_kb(field))
    else:
        await to_receipt(message, state, user, db, sheets, bot, config)


async def _after_answer(message: Message, state: FSMContext, user: dict, db, sheets, bot, config) -> None:
    sync.push(db, sheets, user)
    card.refresh(bot, db, config, user)
    if user.get("status") == ST_FORM:
        await continue_form(message, state, user, db, sheets, bot, config)
        return
    field = next_field(user)
    await state.clear()
    if field:
        await message.answer(QUESTIONS[field], reply_markup=_kb(field))
    else:
        await message.answer(DONE)


@router.callback_query(F.data == "survey:start")
async def cb_survey_start(cb: CallbackQuery, state: FSMContext, db, sheets, bot, config, **_):
    await cb.answer()
    user = await db.get(cb.from_user.id)
    if not user or not user.get("full_name"):
        await cb.message.answer(t.WELCOME, reply_markup=kb.start_kb())
        return
    if user.get("status") == ST_FORM and not user.get("username"):
        # anketa hali bu savollarga yetmagan — anketaning o'zida so'raladi
        await cb.message.answer(t.ASK_USERNAME, reply_markup=kb.username_kb(cb.from_user.username))
        return
    field = next_field(user)
    if not field:
        await cb.message.answer(ALREADY)
        return
    await state.clear()
    await cb.message.answer(QUESTIONS[field], reply_markup=_kb(field))


@router.callback_query(F.data.startswith("rsv:"))
async def cb_answer(cb: CallbackQuery, state: FSMContext, db, sheets, bot, config, **_):
    _, field, idx = (cb.data.split(":") + ["", ""])[:3]
    user = await db.get(cb.from_user.id)
    if not user or field not in FIELDS or next_field(user) != field:
        await cb.answer("Bu savol allaqachon yopilgan.")
        return
    await cb.answer()
    if field == "university" and idx == "other":
        await _close(cb, f"🎓 {OTHER_UNIVERSITY}")
        await state.set_state(Survey.university_other)
        await cb.message.answer(ASK_UNI_OTHER)
        return
    if not idx.isdigit() or int(idx) >= len(ITEMS[field]):
        return
    value = ITEMS[field][int(idx)]
    await _close(cb, f"{ICONS[field]} {value}")
    user = await db.update(user["user_id"], **{field: value})
    await _after_answer(cb.message, state, user, db, sheets, bot, config)


@router.message(Survey.university_other, F.text)
async def got_university_other(message: Message, state: FSMContext, db, sheets, bot, config, **_):
    value = " ".join(message.text.split())
    if not 2 <= len(value) <= 100:
        await message.answer(ERR_UNI_OTHER)
        return
    user = await db.get(message.from_user.id)
    if not user or next_field(user) != "university":
        await state.clear()
        return
    user = await db.update(user["user_id"], university=value)
    await _after_answer(message, state, user, db, sheets, bot, config)


@router.message(Survey.university_other)
async def bad_university_other(message: Message, **_):
    await message.answer(ERR_UNI_OTHER)


async def _close(cb: CallbackQuery, choice: str) -> None:
    """Savol xabaridan tugmalarni olib, tanlovni ko'rsatadi."""
    try:
        await cb.message.edit_text(f"{cb.message.html_text}\n\n✅ {choice}", reply_markup=None)
    except Exception:
        pass
