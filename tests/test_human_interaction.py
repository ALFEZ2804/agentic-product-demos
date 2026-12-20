import json

import pytest

from engine.cursor import CURSOR_SCRIPT
from engine.executor import _apply_action, _dismiss_blocking_modal, _fill_form
from live.browser import LiveBrowser


async def test_visual_order_not_dom_or_argument_order(html):
    page = await html("""
    <form style="display:grid;grid-template-columns:180px 180px">
      <input aria-label="Last" style="order:3">
      <input aria-label="Middle" style="order:2">
      <input aria-label="First" style="order:1">
    </form>
    <script>window.order=[];
    document.addEventListener("focusin",e=>order.push(e.target.ariaLabel))</script>""")
    values = [{"field": k, "value": k.lower()} for k in ("Middle", "Last", "First")]
    assert await _apply_action(page, dict(action_type="fill", value=json.dumps(values)), "", {})
    assert await page.evaluate("order") == ["First", "Middle", "Last"]
    assert await page.get_by_label("Last").input_value() == "last"


async def test_form_rechecks_after_reactive_change(html):
    page = await html("""<input id="a" aria-label="Area">
    <input aria-label="Zone" oninput="document.getElementById('a').value=''">""")
    with pytest.raises(ValueError, match="changed"):
        await _fill_form(
            page, [dict(field="Area", value="abc"), dict(field="Zone", value="xyz")], {}
        )


async def test_nested_cleanup_before_navigation(html):
    page = await html("""
      <nav role="menu" style="position:fixed"><button onclick="steps.push('next');
      document.querySelector('main').textContent='Another view'">Charts</button></nav>
      <main>Overview</main>
      <div role="dialog" style="position:fixed;inset:50px;background:white">
        <button aria-haspopup="listbox" aria-expanded="true"
          onclick="steps.push('toggle');this.ariaExpanded='false';optionsList.hidden=true">
          Options</button>
        <div role="listbox" id="optionsList">Blue</div>
        <button onclick="steps.push('close');this.parentElement.hidden=true">Cancel</button>
      </div>
      <script>window.steps=[]</script>""")
    state = {}
    await _apply_action(page, dict(action_type="click", target="Charts"), "", state)
    assert await page.evaluate("steps") == ["toggle", "close", "next"]
    assert set(state["dismissals"].values()) == {"toggle", "close"}


async def test_spoken_reference_moves_real_mouse_without_clicking(html):
    page = await html("""
    <table onclick="window.clicked=true">
      <tr><td>June Park</td><td>Pending</td></tr>
      <tr><td>Max Smith</td><td>Pending</td></tr>
    </table>""")
    await page.evaluate(CURSOR_SCRIPT)
    browser = LiveBrowser()
    browser.page = page
    browser._started = True
    # set_content deja about:blank. Una URL real activa el seguimiento.
    await page.evaluate("history.replaceState(null,'','#demo')")
    browser.spoken("Pending")
    await browser._pointer
    assert await page.locator("td:hover").count() == 0
    browser.spoken("June Park")
    browser.spoken("Pending.")
    await browser._pointer
    assert await page.locator("tr:first-child td:last-child:hover").count() == 1
    assert not await page.evaluate("window.clicked")
    browser.spoken("Max Smith")
    browser.stop_pointing()
    assert browser._pointer is None


async def test_custom_listbox_selection_bound_to_field(html):
    page = await html("""
    <main>
      <div class="field"><label>Priority</label>
        <button id="pick" aria-haspopup="listbox" aria-controls="choices"
                aria-expanded="true">Choose</button></div>
      <div role="listbox" id="choices">
        <div role="option" onclick="pick.textContent=this.innerText;
          pick.ariaExpanded='false';choices.hidden=true">High</div>
      </div>
    </main>""")
    with pytest.raises(ValueError):
        await _apply_action(
            page, dict(action_type="select", target="Category", value="High"), "", {}
        )
    assert await _apply_action(
        page, dict(action_type="select", target="Priority", value="High"), "", {}
    )
    assert await page.locator("#pick").inner_text() == "High"


async def test_remembers_successful_escape_within_session(html):
    page = await html("""
      <div role="dialog" aria-label="Preview">
        <button onclick="attempts++">Close</button>
      </div>
      <script>
        window.attempts=0;
        document.onkeydown=e=>{
          if(e.key==='Escape') document.querySelector('div').hidden=true
        };
      </script>""")
    state = {}
    await _dismiss_blocking_modal(page, state)
    await page.evaluate("document.querySelector('div').hidden=false")
    await _dismiss_blocking_modal(page, state)
    assert await page.evaluate("attempts") == 1
    assert await page.get_by_role("dialog").count() == 0
