import {
  S,
  $,
  $$,
  api,
  btn,
  esc,
  icon,
  toast,
  showModal,
  closeModal,
  currentRole,
  currentInstructions,
  providerLabel,
  providerIcon,
  roleIcon,
  modeIcon,
} from './common.js'
let temp = {},
  tab = 'model',
  role,
  instructions,
  advanced = false,
  cleared = false,
  pendingKey = {},
  currentKey = '',
  keyOrigin = ''
let hooks = {}
let presets = []
const builtins = [
  {
    id: 'writing',
    role: 'writer',
    name: '会后客户跟进',
    body: '站在我方采购人员的角度，写给刚见过面的展商代表。先用一句话感谢对方展位上的演示，再提一到两个具体问题，约定清晰的下一步。只写可直接发送的正文。避免虚构人名、价格和承诺。',
  },
  {
    id: 'evidence',
    role: 'research',
    name: '决策备忘录',
    body: '开头给出有条件的推荐，紧接着说明依据。不同选项采用相同的比较指标。逐一核对原始资料，严格区分已经演示的能力、口头承诺和待验证假设。给重要结论标注文件名或链接。最后列出会改变结论的缺失信息。',
  },
  {
    id: 'cost',
    role: 'general',
    name: '费用与报价复核',
    body: '先明确计费周期、币种和税率口径。用工具计算，分别列出单价、数量、实付比例、一次性成本与合计。交付时列出公式，金额保留两位小数。缺乏依据的费项不要自行添加。',
  },
  {
    id: 'project',
    role: 'code',
    name: '代码协作与验收',
    body: '先阅读相关源文件和用户指定的规范，明确接口与不能改变的行为。优先做最小可验证修改。保留现有注释和调用方式。交付时说明改了哪些文件、做了哪些检查、还有什么未验证。不要把静态检查描述成运行测试已通过。',
  },
]
function presetBar() {
  return `<div class="preset-wrap"><div class="preset-row">
 <select aria-label="常用指令" id="preset-select"><option value="">选择常用指令…</option>
 ${[...presets, ...builtins].map((p) => option(p.id, (builtins.includes(p) ? '内置 · ' : '') + p.name, '')).join('')}</select>
 ${btn('insert-preset', 'plus', '加入指令', '', 'secondary') + btn('new-preset', 'bookmark-plus', '存为常用指令', '', 'icon-btn') + btn('delete-preset', 'trash-2', '移除此指令', '', 'icon-btn')}
 </div><div id="preset-new" hidden><input id="preset-name" maxlength="42" placeholder="为当前会话指令命名"><button data-action="save-preset" class="secondary">保存</button></div>
 <div id="preset-remove" hidden><span>从常用指令中移除？</span><button class="plain" data-action="cancel-remove">取消</button><button class="plain danger" data-action="confirm-remove">移除</button></div>
 <small id="preset-tip"></small></div>`
}
async function refreshPresets() {
  presets = await api('presets')
  const bar = $('#preset-bar')
  if (!bar) return
  bar.innerHTML = presetBar()
  const select = $('#preset-select')
  const change = () => {
    const selected = [...presets, ...builtins].find((p) => p.id === select.value)
    $('[data-action="delete-preset"]').hidden = !selected || builtins.includes(selected)
    $('[data-action="insert-preset"]').disabled = !selected
    $('#preset-remove').hidden = true
    $('#preset-tip').textContent = selected
      ? '将切换为「' + S.roles[selected.role][0] + '」角色并追加以下指令。' + selected.body.slice(0, 120)
      : ''
  }
  select.onchange = change
  change()
}
export function setSettingsHooks(o) {
  hooks = o
}
const option = (v, t, sel) => `<option value="${esc(v)}" ${v === sel ? 'selected' : ''}>${esc(t)}</option>`
const labeled = (key, label, v, max = 300) =>
  `<label class="field"><span>${label}</span><input data-cfg="${key}" autocomplete="off" value="${esc(v)}" maxlength="${max}"></label>`
const choice = (key, label, opts, val) =>
  `<label class="field"><span>${label}</span><select data-cfg="${key}">${opts.map(([v, t]) => option(v, t, val)).join('')}</select></label>`
const check = (key, label, sub, val) =>
  `<label class="switch-row"><span><b>${label}</b><small>${sub}</small></span><input data-cfg="${key}" role="switch" type="checkbox" ${val ? 'checked' : ''}></label>`
const tabs = [
  ['model', 'cpu', '模型连接'],
  ['prompt', 'sliders-horizontal', '系统提示词'],
  ['control', 'shield-check', '运行与权限'],
  ['about', 'circle-help', '关于 Muse'],
]
export function settings(where = 'model', provider = '') {
  temp = { ...S.cfg, mode: S.mode }
  if (provider) temp.provider = provider
  role = currentRole()
  instructions = currentInstructions()
  advanced = false
  cleared = false
  pendingKey = {}
  keyOrigin = ''
  tab = where
  draw()
}
function read() {
  for (const el of $$('[data-cfg]')) {
    const key = el.dataset.cfg
    temp[key] = el.type === 'checkbox' ? el.checked : el.type === 'number' ? Number(el.value) : el.value
  }
  if ($('#enter-key')) {
    pendingKey[keyOrigin] = $('#enter-key').value
  }
  if ($('#rules')) instructions = $('#rules').value
  if ($('#role')) role = $('#role').value
}
function modelForm() {
  const c = temp,
    p = c.provider
  const flags = { saved: '本机已加密保存', environment: '将读取系统环境变量', '': '尚未填写' }
  keyOrigin = p + ':' + (p === 'custom' ? c.custom_url : '')
  currentKey = pendingKey[keyOrigin] || ''
  const hint = c.keys[p] || ''
  return `<p class="setting-intro">更换模型后，从下一条任务起生效。正在运行的任务保持原配置。</p>
  <div class="provider-cards">${Object.keys(providerLabel)
    .map(
      (k) =>
        `<button data-action="provider" data-id="${k}" class="provider ${k === p ? 'active' : ''}">${icon(providerIcon[k], 21)}<b>${providerLabel[k]}</b>${k === p ? icon('check', 14) : ''}</button>`,
    )
    .join('')}</div>
  ${
    p === 'local'
      ? `<div class="model-facts"><span class="bullet ${c.local_ready ? '' : 'offline'}"></span><div><b>Qwen3.5 2B</b><small>${c.local_ready ? '已安装 · CPU 推理 · 约 1.28 GB' : '未安装，请运行项目中的「安装本地模型.cmd」'}</small></div></div>
  ${check('local_think', '深度思考', '用于更复杂的问题。本机生成时间会增加。', c.local_think)}
  <p class="hint-box">推理只在本机进行，无需密钥。首次使用需加载模型。小模型有时会漏掉要求，重要事实请对照资料复核。</p>`
      : `${
          p === 'deepseek'
            ? choice(
                'deepseek_model',
                '模型',
                [
                  ['deepseek-flash', 'DeepSeek Flash'],
                  ['deepseek-v4-pro', 'DeepSeek V4 Pro'],
                ],
                c.deepseek_model,
              )
            : labeled('custom_url', '接口地址', c.custom_url) +
              labeled('custom_model', '模型名称', c.custom_model)
        }
    <label class="field"><span>API 密钥 ${p === 'custom' ? '<small>可选</small>' : ''}</span>
     <input type="password" id="enter-key" autocomplete="new-password" placeholder="${cleared ? '保存后清除本机密钥' : flags[hint] + (hint ? '，留空则保持' : '')}" maxlength="2048">
    </label>
    ${hint === 'saved' ? btn('clear-key', 'trash-2', cleared ? '撤销移除' : '移除已保存的密钥', '', 'plain danger') : ''}
    ${
      p === 'deepseek'
        ? choice(
            'deepseek_effort',
            '推理强度',
            [
              ['off', '关闭 · 快速回答'],
              ['low', '低'],
              ['high', '高'],
              ['max', '最高'],
            ],
            c.deepseek_effort,
          )
        : ''
    }
    <p class="hint-box">${p === 'deepseek' ? '使用 DeepSeek 官方 API，调用产生的费用由服务商计费。' : '请选择支持工具调用和流式输出的 Chat Completions 接口。'} 密钥用 Windows 当前账户加密保存在本机。模型能看到本轮指令、历史、偏好、附件与工具返回的内容。</p>`
  }
  <div class="test-row">${btn('test-model', 'plug-zap', '测试连接', '', 'secondary')}<span id="test-msg" role="status"></span></div>`
}
function promptForm() {
  return `<p class="setting-intro">基础规则负责工具和权限，你的提示词决定角色、风格和交付要求。</p>
 <label class="field"><span>本次会话角色</span><select id="role">${Object.entries(S.roles)
   .map(([k, v]) => option(k, v[0], role))
   .join('')}</select><small id="role-tip">${esc(S.roles[role][1])}</small></label>
 <label class="field"><span>个人系统提示词<small>应用于所有会话</small></span>
 <textarea rows="5" data-cfg="system" maxlength="7000" placeholder="例如，先给我决策建议，再列出证据。默认用中文，遇到金额时写清单位和税率。">${esc(temp.system)}</textarea></label>
 <label class="field"><span>当前会话指令<small>仅限此会话</small></span><textarea id="rules" rows="3" maxlength="4000" placeholder="这次写给谁看？有哪些必须遵守的领域规范？">${esc(instructions)}</textarea></label>
 <div id="preset-bar"></div>
 <details id="prompt-view"><summary>${icon('layers', 16)}预览组合后的系统提示词${icon('chevron-down', 14)}</summary><div id="prompt-layers"></div></details>`
}
function permissionForm() {
  return `<p class="setting-intro">权限由本机应用控制。提示词无法跳过确认或开放未启用的工具。</p>
 ${choice(
   'mode',
   '默认执行模式',
   Object.entries(S.modes).map(([k, v]) => [k, v[0]]),
   temp.mode,
 )}
 ${choice(
   'role',
   '新会话默认角色',
   Object.entries(S.roles).map(([k, v]) => [k, v[0]]),
   temp.role,
 )}
 <label class="field"><span>每条任务的最大模型轮数</span><input type="number" data-cfg="max_steps" min="3" max="30" value="${temp.max_steps}"><small>允许 3 至 30 轮。接近上限时，助手会整理已有结果。</small></label>
 ${check('sources_only', '始终只查原件', '查证任务会自动排除历史稿和记忆。开启后其他任务也不读取历史成果，编辑成果时可关闭。', temp.sources_only)}
 ${check('memory', '使用长期记忆', '把已保存的偏好提供给模型。原件核对不使用记忆。', temp.memory)}
 ${check('web', '读取指定网页', '仅公开 HTTPS 链接。每次访问前都要你确认。', temp.web)}
 <details class="budget-options"><summary>执行时长、用量与费用</summary>
 <p>各项填 0 表示不设上限。每次继续任务会重新计预算。估算用量无法替代服务商的账单限额。</p>
 ${[
   ['max_seconds', '最长执行秒数（不含等你确认）', 86400],
   ['max_tokens', '累计 token 上限', 10000000],
   ['max_cost_fen', '远程模型费用上限（分）', 100000000],
   ['input_price', '输入单价（分 / 百万 tokens）', 100000000],
   ['output_price', '输出单价（分 / 百万 tokens）', 100000000],
 ]
   .map(
     ([k, label, max]) =>
       `<label class="field"><span>${label}</span><input type="number" data-cfg="${k}" min="0" max="${max}" value="${temp[k]}"></label>`,
   )
   .join('')}
 <p>费用按设置的输入、输出单价估算。切换服务后请核对单价。本地推理不计 API 费用。</p></details>
 <p class="hint-box">导入的资料只读。写文件、改成果和添加记忆都需要确认。不会运行终端命令、自动发信或接管浏览器。</p>`
}
function about() {
  return `<div class="about-mark"><img src="/mark.svg" width="52" height="52" alt=""><strong>MuseAgent</strong><small>${esc(S.version)}</small></div>
 <p class="setting-intro">一个在本机运行的个人工作助手。通过模型调用工具，查资料、分析数据、编写并核对文件。示例展商均为虚构。</p>
 <h4>数据与隐私</h4>
 <p>会话、记忆、上传资料的文本和成果保存在应用的 data 目录。资料会成为工具可检索的内容。使用远程模型时，相关内容将发送给对应服务商。</p>
 <h4>运行方式</h4><p>采购批次核算不调用模型。未安装模型时也可核对原件中的承诺。通用对话默认使用本机 Qwen3.5 2B。模型空闲 10 分钟后释放，服务连续 2 小时未使用时退出。关闭页面不会停止运行中的任务。</p>
 <h4>快捷操作</h4>
 <div class="shortcuts"><span>新建任务</span><kbd>Ctrl K</kbd><span>搜索会话</span><kbd>Ctrl /</kbd><span>发送任务</span><kbd>Enter</kbd><span>换行</span><kbd>Shift Enter</kbd></div>
 <button class="secondary" data-action="shutdown">${icon('power', 16)}退出本地服务</button>`
}
function draw() {
  const title = tabs.find((t) => t[0] === tab)[2]
  showModal(
    `<div class="settings-layout">
 <div class="setting-nav"><h2>设置</h2>${tabs.map(([k, i, t]) => btn('setting-tab', i, t, k, k === tab ? 'active' : '')).join('')}</div>
 <div class="settings-main">
 <header><h3>${title}</h3>${btn('close-modal', 'x', '关闭', '', 'icon-btn')}</header>
 <div class="settings-body">${tab === 'model' ? modelForm() : tab === 'prompt' ? promptForm() : tab === 'control' ? permissionForm() : about()}</div>
 <footer><span id="settings-error" class="danger" role="status"></span><span class="grow"></span>${btn('close-modal', '', tab === 'about' ? '关闭' : '取消', '', 'secondary')}${tab !== 'about' ? btn('save-settings', '', '保存设置', '', 'primary') : ''}</footer>
 </div></div>`,
    'settings-modal',
    'settings',
  )
  if ($('#enter-key')) $('#enter-key').value = currentKey
  if ($('#role')) $('#role').onchange = (e) => ($('#role-tip').textContent = S.roles[e.target.value][1])
  if (tab === 'prompt') {
    refreshPresets().catch((e) => toast(e.message, 'bad'))
    for (const el of $$('textarea,select', $('.settings-body')))
      el.addEventListener('input', () => ($('#prompt-view').open = false))
  }
  if ($('#prompt-view'))
    $('#prompt-view').ontoggle = async (e) => {
      if (!e.target.open) return
      read()
      const target = $('#prompt-layers')
      target.textContent = '正在组合…'
      try {
        const blocks = await api('prompt', {
          config: temp,
          role,
          instructions,
          only_attached: S.onlyAttached && S.files.length > 0,
        })
        target.innerHTML = blocks
          .map((b) => `<h5>${esc(b.name)}</h5><div class="pre">${esc(b.text)}</div>`)
          .join('')
      } catch (e) {
        target.textContent = e.message
      }
    }
}
function payload() {
  read()
  const k = temp.provider + ':' + (temp.provider === 'custom' ? temp.custom_url : '')
  if (
    keyOrigin.startsWith('custom:') &&
    temp.provider === 'custom' &&
    keyOrigin !== k &&
    pendingKey[keyOrigin]
  ) {
    pendingKey[k] = pendingKey[keyOrigin]
    pendingKey[keyOrigin] = ''
    keyOrigin = k
  }
  return { config: temp, key: pendingKey[k] || '', clear: cleared }
}
export async function settingAction(action, id, el) {
  if (action === 'insert-preset') {
    const p = [...presets, ...builtins].find((p) => p.id === $('#preset-select').value)
    if (!p) return
    const value = [$('#rules').value.trim(), p.body].filter(Boolean).join('\n\n')
    if (value.length > 4000) throw Error('指令超过 4000 字，请先精简。')
    $('#role').value = p.role
    $('#role-tip').textContent = S.roles[p.role][1]
    $('#rules').value = value
    $('#rules').focus()
    $('#prompt-view').open = false
    $('#preset-tip').textContent = '已加入。保存设置后生效。'
    return
  }
  if (action === 'new-preset') {
    if (!$('#rules').value.trim()) throw Error('请先输入一段当前会话指令。')
    $('#preset-new').hidden = false
    $('#preset-name').focus()
    return
  }
  if (action === 'save-preset') {
    await api('preset', { name: $('#preset-name').value, body: $('#rules').value, role: $('#role').value })
    await refreshPresets()
    $('#preset-tip').textContent = '已存在本机。其他会话也可选用。'
    return
  }
  if (action === 'delete-preset') {
    $('#preset-remove').hidden = false
    return
  }
  if (action === 'cancel-remove') {
    $('#preset-remove').hidden = true
    return
  }
  if (action === 'confirm-remove') {
    await api('delete-preset', { id: $('#preset-select').value })
    return refreshPresets()
  }
  if (action === 'setting-tab') {
    payload()
    tab = id
    draw()
    return
  }
  if (action === 'provider') {
    payload()
    temp.provider = id
    cleared = false
    draw()
    return
  }
  if (action === 'clear-key') {
    cleared = !cleared
    read()
    pendingKey[keyOrigin] = ''
    draw()
    return
  }
  if (action === 'test-model') {
    const target = $('#test-msg')
    const payloadNow = payload()
    target.className = ''
    target.textContent = '正在发送一条简短测试请求…'
    el.disabled = true
    try {
      const r = await api('test', payloadNow)
      target.className = 'success'
      target.textContent = '连接成功 · ' + r.model + ' · ' + (r.ms / 1000).toFixed(1) + ' 秒'
    } catch (e) {
      target.className = 'danger'
      target.textContent = e.message
    } finally {
      el.disabled = false
    }
    return
  }
  if (action === 'save-settings') {
    const err = $('#settings-error')
    el.disabled = true
    try {
      const p = payload()
      const mode = temp.mode
      S.cfg = await api('settings', p)
      S.mode = mode
      if (S.t) {
        S.t = await api('thread', { id: S.t.id, role, instructions })
      } else {
        S.draftRole = role !== currentRole() ? role : temp.role
        S.instructions = instructions
      }
      pendingKey = {}
      currentKey = ''
      closeModal()
      await hooks.updated()
      toast('设置已保存，将从下一条任务生效')
    } catch (e) {
      err.textContent = e.message
    } finally {
      el.disabled = false
    }
  }
}
export function clearSecrets() {
  pendingKey = {}
  currentKey = ''
}
