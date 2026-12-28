// npm install Playwright separately. Use only a disposable, unsigned browser profile.
const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const url = process.argv[2]
const uiOnly = process.argv.includes('--ui-only')
const ctxOptions = {headless:true, channel:process.env.CHROME_CHANNEL || 'chrome',
  args:['--disable-gpu','--renderer-process-limit=2'],viewport:{width:1280,height:840}}
;(async () => {
  const ctx = await chromium.launchPersistentContext('', ctxOptions)
  const page = ctx.pages()[0]
  const errors = []
  ctx.on('request', req => {
    const dest = new URL(req.url())
    if (dest.origin !== new URL(url).origin || dest.pathname.startsWith('/api/') || req.method() !== 'GET')
      errors.push('Unexpected request ' + dest.pathname)
  })
  page.on('console', msg => {if(msg.type()==='error') console.error(msg.text().slice(0,200))})
  page.on('pageerror',err=>errors.push(err.message))
  page.on('dialog',d=>d.accept())
  const button = name => page.getByRole('button',{name,exact:true}).first().click()
  const see = (text, timeout = 20000) => page.getByText(text,{exact:false}).first().waitFor({timeout})
  const load = async () => {
    await page.reload()
    await page.locator('.queue-lock').waitFor({state:'hidden'})
  }
  async function add(name,prompt,ai=false) {
    await button('+ New task')
    await page.fill('[name=name]',name)
    await page.fill('[name=prompt]',prompt)
    if (ai) await page.selectOption('select[name=action]','ai')
    await button('Save task')
    await see(name)
  }
  try {
    page.setDefaultTimeout(12000)
    await page.goto(url,{timeout:45000})
    await see('Browser limits')
    await page.locator('.queue-lock').waitFor({state:'hidden'})
    for (const width of [320,390,768,1280]) {
      await page.setViewportSize({width,height:840})
      assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth), 'width '+width)
      if (process.env.CAPTURE && [390,1280].includes(width))
        await page.screenshot({path:process.env.CAPTURE+width+'.png'})
    }
    await button('Sandbox')
    await page.getByText('notes.txt',{exact:true}).click()
    await button('Edit')
    await page.locator('textarea[spellcheck=false]').fill('Lighthouse field notes 27')
    await button('Save')
    await load()
    await button('Sandbox')
    await page.getByText('notes.txt',{exact:true}).click()
    await see('Lighthouse field notes 27')
    await load()
    console.log('PASS original UI, widths and sandbox edit/reload')
    await button('Scheduler')
    await add('Discard me','Not due')
    await page.getByTitle('Disable',{exact:true}).click()
    await see('Cancelled')
    await add('Review notes','Check cedar map')
    await page.getByText('Review notes',{exact:true}).click()
    await button('Edit task')
    await page.fill('[name=prompt]','Check harbor map')
    await button('Save task')
    await load()
    await button('Scheduler')
    await see('Check harbor map',30000)
    await button('Complete')
    await see('Completed')
    await see('Cancelled')
    console.log('PASS reminder execution, edit, cancellation, reload and completion')
    await button('Reload')
    await see('writing-break')
    await page.getByTitle('Disable',{exact:true}).first().click()
    await ctx.setOffline(true)
    await add('Picnic','Write a short invitation to a picnic in the park.',true)
    await see('Retrying',25000)
    await ctx.setOffline(false)
    console.log('PASS schedule.md and actual AI failure with retry')
    if (!uiOnly) {
      const progress = setInterval(async () => console.log(await page.locator('.browser-strip span').innerText().catch(()=>'')),10000)
      try {
        await page.getByText(/Scheduled: Picnic|Picnic stopped/).first().waitFor({timeout:190000})
        await see('Scheduled: Picnic',3000)
      } finally {clearInterval(progress)}
      console.log('Scheduled output',await page.locator('.prose').last().innerText())
      await button('Scheduler')
      const prompt = 'Explain why a rainbow appears after rain in two sentences.'
      await page.fill('textarea[placeholder*="Message Nexus"]',prompt)
      await button('Send')
      await page.locator('.prose').nth(1).waitFor({timeout:60000})
      await see('SmolLM2 ready',60000)
      await page.locator('.prose').nth(1).filter({hasText:/\S{3}/}).waitFor()
      const reply = await page.locator('.prose').last().innerText()
      console.log('Chat output',reply)
      assert(reply.length>10 && !reply.includes('Model unavailable'))
      await load()
      await see(prompt)
      await button('History')
      await see('Step 1')
      await page.getByText('Step 1',{exact:true}).click()
      await see('Scheduled: Picnic')
      console.log('PASS inference, checkpoints and history')
    }
    await button('Reset')
    await page.waitForEvent('load',{timeout:12000}).catch(()=>{})
    await see('Browser limits')
    await page.locator('.queue-lock').waitFor({state:'hidden'})
    await button('Scheduler')
    await see('No scheduled jobs.')
    assert.equal(await page.locator('.prose').count(),0)
    assert.deepEqual(errors,[])
    console.log('PASS reset and request isolation')
  } catch(error) {
    console.log((await page.locator('body').innerText()).slice(0,1200),errors)
    throw error
  } finally { await ctx.close() }
})().catch(error=>{console.error(error); process.exitCode=1})
