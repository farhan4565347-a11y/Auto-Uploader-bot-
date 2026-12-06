"""Caption manager: per-video caption tools and reusable templates."""
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database import Database
from keyboards.admin_keyboard import CANCEL, HOME, confirm_kb, kb
from keyboards.video_keyboard import caption_menu_kb
from utils.helpers import caption_display, esc, iarg, input_html, show
from utils.validators import CAPTION_LIMIT, apply_template, validate_caption

router = Router()
HINT = (f"Telegram HTML is supported: <code>&lt;b&gt;bold&lt;/b&gt;</code>, <code>&lt;i&gt;italic&lt;/i&gt;</code>, "
        f"<code>&lt;u&gt;</code>, <code>&lt;code&gt;</code>, <code>&lt;a href=\"...\"&gt;</code>. Max {CAPTION_LIMIT} characters.")


class CaptionInput(StatesGroup):
    text = State()


class SaveTemplate(StatesGroup):
    name = State()


class NewTemplate(StatesGroup):
    name = State()
    text = State()


# ---------------- per-video caption tools ----------------
async def _menu_text(video: dict) -> str:
    return f"📝 <b>Caption Manager — Video #{video['id']}</b>\n\n<b>Current caption:</b>\n{caption_display(video)}"


async def _video(cb, db):
    v = await db.get_video(iarg(cb.data, 2) or 0)
    if not v:
        await cb.answer("Video record not found.", show_alert=True)
    return v


@router.callback_query(F.data.startswith("cp:menu:"))
async def cb_menu(cb: CallbackQuery, db: Database, state: FSMContext):
    v = await _video(cb, db)
    if not v:
        return
    await cb.answer()
    await state.clear()
    await show(cb, await _menu_text(v), caption_menu_kb(v["id"]))


@router.callback_query(F.data.startswith("cp:edit:") | F.data.startswith("cp:add:"))
async def cb_input(cb: CallbackQuery, db: Database, state: FSMContext):
    v = await _video(cb, db)
    if not v:
        return
    mode = cb.data.split(":")[1]
    await cb.answer()
    await state.set_state(CaptionInput.text)
    await state.update_data(vid=v["id"], mode=mode)
    verb = "new caption (replaces the current one)" if mode == "edit" else "text to append to the current caption"
    await show(cb, f"{'✏️' if mode == 'edit' else '➕'} Send the {verb}.\n\n{HINT}", kb([CANCEL]))


@router.message(CaptionInput.text)
async def msg_caption(message: Message, state: FSMContext, db: Database):
    data = await state.get_data()
    v = await db.get_video(data.get("vid", 0))
    if not v:
        await state.clear()
        await message.answer("❌ Video record not found.", reply_markup=kb([HOME]))
        return
    if not message.text:
        await message.answer("❌ Please send the caption as text.", reply_markup=kb([CANCEL]))
        return
    text = input_html(message)
    new = text if data.get("mode") == "edit" or not v.get("caption") else f"{v['caption']}\n{text}"
    ok, err = validate_caption(new)
    if not ok:
        await message.answer(f"❌ {esc(err)}\n\nSend a corrected caption.", reply_markup=kb([CANCEL]))
        return
    await db.set_caption(v["id"], new)
    await db.log(message.from_user.id, "caption_update", f"#{v['id']} ({data.get('mode')})")
    await state.clear()
    v["caption"] = new
    await message.answer("✅ Caption saved.\n\n" + await _menu_text(v), reply_markup=caption_menu_kb(v["id"]))


@router.callback_query(F.data.startswith("cp:rm:"))
async def cb_remove(cb: CallbackQuery, db: Database):
    v = await _video(cb, db)
    if not v:
        return
    await cb.answer("Caption removed")
    await db.set_caption(v["id"], "")
    v["caption"] = ""
    await db.log(cb.from_user.id, "caption_remove", f"#{v['id']}")
    await show(cb, await _menu_text(v), caption_menu_kb(v["id"]))


@router.callback_query(F.data.startswith("cp:orig:"))
async def cb_orig(cb: CallbackQuery, db: Database):
    v = await _video(cb, db)
    if not v:
        return
    await cb.answer("Original restored")
    await db.set_caption(v["id"], v.get("original_caption"))
    v["caption"] = v.get("original_caption")
    await show(cb, await _menu_text(v), caption_menu_kb(v["id"]))


@router.callback_query(F.data.startswith("cp:def:"))
async def cb_default(cb: CallbackQuery, db: Database):
    v = await _video(cb, db)
    if not v:
        return
    tpl = await db.get_default_template()
    if not tpl:
        await cb.answer("No default template set. Create one in Caption Manager.", show_alert=True)
        return
    new = apply_template(tpl["text"], v.get("caption"), v.get("file_name"))
    ok, err = validate_caption(new)
    if not ok:
        await cb.answer(f"Template result invalid: {err}", show_alert=True)
        return
    await cb.answer("Default applied")
    await db.set_caption(v["id"], new)
    v["caption"] = new
    await db.log(cb.from_user.id, "caption_default", f"#{v['id']} tpl {tpl['name']}")
    await show(cb, await _menu_text(v), caption_menu_kb(v["id"]))


@router.callback_query(F.data.startswith("cp:prev:"))
async def cb_preview(cb: CallbackQuery, db: Database):
    v = await _video(cb, db)
    if not v:
        return
    await cb.answer()
    cap = v.get("caption")
    body = "<i>(no caption — video will be published without text)</i>" if not cap else cap
    await show(cb, f"👁 <b>Final caption preview</b>\n\n{body}",
               kb([("✏️ Edit", f"cp:edit:{v['id']}"), ("⬅️ Back", f"cp:menu:{v['id']}")]))


@router.callback_query(F.data.startswith("cp:tpl:"))
async def cb_save_tpl(cb: CallbackQuery, db: Database, state: FSMContext):
    v = await _video(cb, db)
    if not v:
        return
    if not v.get("caption"):
        await cb.answer("This video has no caption to save.", show_alert=True)
        return
    await cb.answer()
    await state.set_state(SaveTemplate.name)
    await state.update_data(text=v["caption"], vid=v["id"])
    await show(cb, "💾 Send a <b>name</b> for this template (max 40 characters):", kb([CANCEL]))


@router.message(SaveTemplate.name)
async def msg_save_tpl(message: Message, state: FSMContext, db: Database):
    name = (message.text or "").strip()
    if not 1 <= len(name) <= 40:
        await message.answer("❌ Name must be 1–40 characters.", reply_markup=kb([CANCEL]))
        return
    data = await state.get_data()
    if any(t["name"].lower() == name.lower() for t in await db.list_templates()):
        await message.answer("❌ A template with this name exists. Send a different name.", reply_markup=kb([CANCEL]))
        return
    await db.add_template(name, data["text"], message.from_user.id)
    await db.log(message.from_user.id, "template_add", name)
    await state.clear()
    await message.answer(f"✅ Template <b>{esc(name)}</b> saved.",
                         reply_markup=kb([("⬅️ Back to Caption", f"cp:menu:{data['vid']}"), HOME]))


# ---------------- template manager ----------------
@router.callback_query(F.data == "m:captions")
async def cb_templates_menu(cb: CallbackQuery, db: Database):
    await cb.answer()
    n = len(await db.list_templates())
    await show(cb, f"📝 <b>Caption Manager</b>\n\nSaved templates: <b>{n}</b>\n\n"
                   f"Use <code>{{caption}}</code> in a template to keep the video's own caption, and "
                   f"<code>{{filename}}</code> for the file name.\nTo edit a video's caption, open it from Video Manager.",
               kb([("📋 List Templates", "t:list"), ("➕ New Template", "t:new")],
                  [("⭐ Set Default", "t:pick:def"), ("🗑 Delete Template", "t:pick:del")], [HOME]))


@router.callback_query(F.data == "t:list")
async def cb_tlist(cb: CallbackQuery, db: Database):
    await cb.answer()
    tpls = await db.list_templates()
    if not tpls:
        await show(cb, "📭 No templates yet.", kb([("➕ New Template", "t:new")], [("⬅️ Back", "m:captions"), HOME]))
        return
    rows = [[(f"{'⭐ ' if t['is_default'] else ''}{t['name']}", f"t:view:{t['id']}")] for t in tpls]
    rows.append([("⬅️ Back", "m:captions"), HOME])
    await show(cb, "📋 <b>Caption Templates</b>", kb(*rows))


@router.callback_query(F.data.startswith("t:view:"))
async def cb_tview(cb: CallbackQuery, db: Database):
    t = await db.get_template(iarg(cb.data, 2) or 0)
    if not t:
        await cb.answer("Template not found.", show_alert=True)
        return
    await cb.answer()
    await show(cb, f"📝 <b>{esc(t['name'])}</b>{' ⭐ default' if t['is_default'] else ''}\n\n{t['text']}",
               kb([("⭐ Set Default", f"t:def:{t['id']}"), ("🗑 Delete", f"t:del:{t['id']}")],
                  [("⬅️ Back", "t:list"), HOME]))


@router.callback_query(F.data.startswith("t:pick:"))
async def cb_tpick(cb: CallbackQuery, db: Database):
    action = cb.data.split(":")[2]
    if action not in ("def", "del"):
        await cb.answer("Invalid request", show_alert=True)
        return
    tpls = await db.list_templates()
    if not tpls:
        await cb.answer("No templates yet.", show_alert=True)
        return
    await cb.answer()
    rows = [[(t["name"], f"t:{action}:{t['id']}")] for t in tpls]
    rows.append([("⬅️ Back", "m:captions")])
    await show(cb, "Select a template:", kb(*rows))


@router.callback_query(F.data.startswith("t:def:"))
async def cb_tdef(cb: CallbackQuery, db: Database):
    t = await db.get_template(iarg(cb.data, 2) or 0)
    if not t:
        await cb.answer("Template not found.", show_alert=True)
        return
    await cb.answer("Default set ⭐")
    await db.set_default_template(t["id"])
    await db.log(cb.from_user.id, "template_default", t["name"])
    await show(cb, f"⭐ <b>{esc(t['name'])}</b> is the default caption template.", kb([("⬅️ Back", "m:captions"), HOME]))


@router.callback_query(F.data.startswith("t:del:"))
async def cb_tdel(cb: CallbackQuery, db: Database):
    t = await db.get_template(iarg(cb.data, 2) or 0)
    if not t:
        await cb.answer("Template not found.", show_alert=True)
        return
    await cb.answer()
    await show(cb, f"🗑 Delete template <b>{esc(t['name'])}</b>?", confirm_kb(f"t:dely:{t['id']}", "m:captions"))


@router.callback_query(F.data.startswith("t:dely:"))
async def cb_tdely(cb: CallbackQuery, db: Database):
    t = await db.get_template(iarg(cb.data, 2) or 0)
    if not t:
        await cb.answer("Template not found.", show_alert=True)
        return
    await cb.answer("Deleted")
    await db.delete_template(t["id"])
    await db.log(cb.from_user.id, "template_delete", t["name"])
    await show(cb, f"✅ Template <b>{esc(t['name'])}</b> deleted.", kb([("⬅️ Back", "m:captions"), HOME]))


@router.callback_query(F.data == "t:new")
async def cb_tnew(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.clear()
    await state.set_state(NewTemplate.name)
    await show(cb, "➕ <b>New Template</b> — Step 1/2\n\nSend a name (max 40 characters):", kb([CANCEL]))


@router.message(NewTemplate.name)
async def msg_tname(message: Message, state: FSMContext, db: Database):
    name = (message.text or "").strip()
    if not 1 <= len(name) <= 40:
        await message.answer("❌ Name must be 1–40 characters.", reply_markup=kb([CANCEL]))
        return
    if any(t["name"].lower() == name.lower() for t in await db.list_templates()):
        await message.answer("❌ A template with this name exists. Send a different name.", reply_markup=kb([CANCEL]))
        return
    await state.update_data(name=name)
    await state.set_state(NewTemplate.text)
    await message.answer(f"Step 2/2 — Send the template text.\n\n{HINT}", reply_markup=kb([CANCEL]))


@router.message(NewTemplate.text)
async def msg_ttext(message: Message, state: FSMContext, db: Database):
    if not message.text:
        await message.answer("❌ Send the template as text.", reply_markup=kb([CANCEL]))
        return
    text = input_html(message)
    ok, err = validate_caption(text.replace("{caption}", "").replace("{filename}", ""))
    if not ok:
        await message.answer(f"❌ {esc(err)}", reply_markup=kb([CANCEL]))
        return
    name = (await state.get_data())["name"]
    await db.add_template(name, text, message.from_user.id)
    await db.log(message.from_user.id, "template_add", name)
    await state.clear()
    await message.answer(f"✅ Template <b>{esc(name)}</b> saved.", reply_markup=kb([("📝 Caption Manager", "m:captions"), HOME]))
