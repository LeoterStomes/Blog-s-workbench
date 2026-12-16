<template>
  <section class="notes-workspace">
    <header class="notes-heading">
      <div>
        <span class="eyebrow">PRIVATE NOTEBOOK</span>
        <h1>笔记</h1>
        <p>把零散资料、判断和草稿留在这里；需要发布时，再让 Agent 重组为独立博客文章。</p>
      </div>
      <div class="notes-heading-actions">
        <span class="notes-count">{{ notesTotal }} 篇私有笔记</span>
        <button type="button" class="notes-primary" @click="newNoteOpen = true">
          <svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14" /></svg>
          新建笔记
        </button>
      </div>
    </header>

    <div class="notes-layout">
      <aside class="notes-index">
        <label class="notes-search">
          <svg viewBox="0 0 24 24"><path d="M11 18a7 7 0 100-14 7 7 0 000 14zm5-2l5 5" /></svg>
          <input v-model="noteSearch" type="search" placeholder="搜索标题、标签或正文" />
        </label>
        <div class="note-folders">
          <button
            type="button"
            :class="{ active: selectedFolder === 'all' }"
            @click="selectFolder('all')"
          >
            <span class="folder-glyph">⌂</span>
            <strong>全部笔记</strong>
            <small>{{ notesOverview.total }}</small>
          </button>
          <button
            type="button"
            :class="{ active: selectedFolder === 'unfiled' }"
            @click="selectFolder('unfiled')"
          >
            <span class="folder-glyph">·</span>
            <strong>未分类</strong>
            <small>{{ notesOverview.unfiled }}</small>
          </button>
          <div
            v-for="folder in notesOverview.folders"
            :key="folder.id"
            class="note-folder-row"
            :class="{ active: selectedFolder === folder.id }"
          >
            <button type="button" class="note-folder-open" @click="selectFolder(folder.id)">
              <span class="folder-glyph">▰</span>
              <strong>{{ folder.name }}</strong>
              <small>{{ folder.count }}</small>
            </button>
            <button type="button" class="note-folder-action" title="重命名" @click="renameFolder(folder)">✎</button>
            <button type="button" class="note-folder-action danger" title="删除文件夹" @click="removeFolder(folder)">×</button>
          </div>
          <form v-if="folderCreating" class="note-folder-create" @submit.prevent="createFolder">
            <input ref="folderInputRef" v-model="newFolderName" maxlength="100" placeholder="文件夹名称" />
            <button type="submit">创建</button>
            <button type="button" @click="folderCreating = false">×</button>
          </form>
          <button v-else type="button" class="note-folder-add" @click="startFolderCreate">＋ 新建文件夹</button>
        </div>
        <div class="notes-index-meta">
          <span>最近更新</span>
          <small>{{ notesLoading ? '同步中…' : `${notes.length}/${notesTotal}` }}</small>
        </div>
        <div class="notes-list">
          <div
            v-for="note in notes"
            :key="note.id"
            class="note-list-card"
            :class="{ active: currentNote?.id === note.id }"
          >
            <span class="note-list-accent" :class="`accent-${templateAccent(note.template_id)}`" />
            <button type="button" class="note-list-open" @click="selectNote(note.id)">
              <span class="note-list-copy">
              <strong>{{ note.title }}</strong>
              <small v-if="note.summary">{{ note.summary }}</small>
              <span>
                <i>{{ templateName(note.template_id) }}</i>
                <time>{{ formatTime(note.updated_at) }}</time>
              </span>
              </span>
            </button>
            <button type="button" class="note-list-delete" title="删除笔记" @click="removeNote(note)">×</button>
          </div>
          <div v-if="notesError" class="notes-empty error">
            <strong>{{ notesError }}</strong>
            <button type="button" @click="loadNotes(true)">重试</button>
          </div>
          <div v-else-if="!notesLoading && !notes.length" class="notes-empty">
            <strong>{{ noteSearch ? '没有匹配的笔记' : '还没有笔记' }}</strong>
            <small>{{ noteSearch ? '换个关键词试试' : '从一个模板开始记录' }}</small>
          </div>
        </div>
        <button v-if="notesHasMore" type="button" class="notes-load-more" @click="loadNotes(false)">
          加载更多
        </button>
      </aside>

      <main v-if="currentNote" class="note-editor">
        <div v-if="localRecovery" class="note-recovery">
          <span>↺</span>
          <div>
            <strong>发现未同步到服务器的本地修改</strong>
            <small>{{ formatTime(localRecovery.savedAt) }}</small>
          </div>
          <button type="button" @click="restoreLocalDraft">恢复</button>
          <button type="button" @click="discardLocalDraft">放弃</button>
        </div>

        <header class="note-editor-head">
          <input v-model="currentNote.title" class="note-title-input" maxlength="200" aria-label="笔记标题" />
          <div class="note-meta-row">
            <span class="note-template-badge">{{ templateName(currentNote.template_id) }}</span>
            <label class="note-folder-select">
              <span>文件夹</span>
              <select :value="currentNote.folder_id || ''" @change="moveCurrentNote(($event.target as HTMLSelectElement).value)">
                <option value="">未分类</option>
                <option v-for="folder in notesOverview.folders" :key="folder.id" :value="folder.id">{{ folder.name }}</option>
              </select>
            </label>
            <label class="note-tags-input">
              <span>标签</span>
              <input v-model="noteTagsText" placeholder="研究, 待读, 选题" />
            </label>
            <span class="note-save-state" :class="`is-${saveState}`">{{ saveLabel }}</span>
            <button type="button" class="note-agent-trigger" @click="noteAgentOpen = !noteAgentOpen">
              <span>✦</span> 笔记 Agent
            </button>
            <button type="button" class="note-save-button" :disabled="saving || conflict" @click="saveCurrent(true)">
              {{ saving ? '保存中…' : '立即保存' }}
            </button>
          </div>
        </header>

        <div v-if="conflict" class="note-conflict">
          <strong>当前笔记已在其他位置更新</strong>
          <span>为避免覆盖新版本，自动保存已暂停。</span>
          <button type="button" @click="reloadConflict">读取最新版本</button>
        </div>

        <nav class="note-section-tabs" aria-label="笔记章节">
          <button
            v-for="section in currentNote.content.sections"
            :key="section.id"
            type="button"
            :class="{ active: activeSectionId === section.id }"
            @click="scrollToSection(section.id)"
          >
            {{ section.title || '未命名章节' }}
          </button>
          <button type="button" class="note-add-section" @click="addSection">＋ 章节</button>
        </nav>

        <div
          class="note-format-toolbar"
          :class="{ inactive: !activeFormatBlock }"
          aria-label="当前内容块文字格式"
        >
          <span class="note-format-context">
            {{ activeFormatBlock ? formatBlockLabel(activeFormatBlock) : '点击正文设置格式' }}
          </span>
          <div class="note-format-buttons">
            <button type="button" :disabled="!activeFormatBlock" :class="{ active: activeFormatBlock?.bold }" title="加粗 (Ctrl+B)" @mousedown.prevent="toggleBlockFormat('bold')"><b>B</b></button>
            <button type="button" :disabled="!activeFormatBlock" :class="{ active: activeFormatBlock?.italic }" title="斜体 (Ctrl+I)" @mousedown.prevent="toggleBlockFormat('italic')"><i>I</i></button>
            <button type="button" :disabled="!activeFormatBlock" :class="{ active: activeFormatBlock?.underline }" title="下划线 (Ctrl+U)" @mousedown.prevent="toggleBlockFormat('underline')"><u>U</u></button>
          </div>
          <label class="note-format-size">
            <span>Aa</span>
            <select :disabled="!activeFormatBlock" :value="activeFormatBlock?.fontSize || ''" aria-label="字号" @change="setBlockFontSize(($event.target as HTMLSelectElement).value)">
              <option value="">默认</option>
              <option v-for="size in fontSizes" :key="size" :value="size">{{ size }}px</option>
            </select>
          </label>
          <div class="note-format-colors" aria-label="文字颜色">
            <button
              v-for="color in textColors"
              :key="color"
              type="button"
              :style="{ '--format-color': color }"
              :disabled="!activeFormatBlock"
              :class="{ active: activeFormatBlock?.color === color }"
              :title="`文字颜色 ${color}`"
              @mousedown.prevent="setBlockColor(color)"
            />
          </div>
          <div class="note-format-buttons align">
            <button type="button" :disabled="!activeFormatBlock" :class="{ active: (activeFormatBlock?.align || 'left') === 'left' }" title="左对齐" @mousedown.prevent="setBlockAlign('left')">⇤</button>
            <button type="button" :disabled="!activeFormatBlock" :class="{ active: activeFormatBlock?.align === 'center' }" title="居中" @mousedown.prevent="setBlockAlign('center')">↔</button>
            <button type="button" :disabled="!activeFormatBlock" :class="{ active: activeFormatBlock?.align === 'right' }" title="右对齐" @mousedown.prevent="setBlockAlign('right')">⇥</button>
          </div>
          <button type="button" class="note-format-clear" :disabled="!activeFormatBlock" @mousedown.prevent="clearBlockFormat">清除</button>
        </div>

        <div class="note-sections">
          <section
            v-for="(section, sectionIndex) in currentNote.content.sections"
            :id="`note-section-${section.id}`"
            :key="section.id"
            class="note-section"
          >
            <header class="note-section-head">
              <span>{{ String(sectionIndex + 1).padStart(2, '0') }}</span>
              <input v-model="section.title" maxlength="120" aria-label="章节标题" />
              <button
                v-if="currentNote.content.sections.length > 1"
                type="button"
                title="删除章节"
                @click="removeSection(sectionIndex)"
              >
                ×
              </button>
            </header>

            <article
              v-for="(block, blockIndex) in section.blocks"
              :key="block.id"
              class="note-block"
              :class="[`block-${block.type}`, { selected: selectedBlockId === block.id }]"
              :data-block-id="block.id"
              tabindex="0"
              @click="activateFormatContext(block)"
              @click.self="selectedBlockId = block.id"
              @keydown="onBlockKeydown(section, blockIndex, $event)"
            >
              <div class="note-block-gutter">
                <button type="button" class="block-select-handle" title="选择内容块，按 Delete 删除" @mousedown.prevent="selectBlock(block.id, $event)">
                  {{ blockMark(block.type) }}
                </button>
                <button type="button" title="上移" :disabled="blockIndex === 0" @click="moveBlock(section, blockIndex, -1)">↑</button>
                <button type="button" title="下移" :disabled="blockIndex === section.blocks.length - 1" @click="moveBlock(section, blockIndex, 1)">↓</button>
                <button type="button" title="复制" @click="duplicateBlock(section, blockIndex)">⧉</button>
              </div>

              <div class="note-block-body">
                <template v-if="block.type === 'heading'">
                  <div class="note-heading-editor">
                    <select v-model.number="block.level" aria-label="标题级别">
                      <option v-for="level in 6" :key="level" :value="level">H{{ level }}</option>
                    </select>
                    <input
                      v-model="block.text"
                      :class="`level-${block.level}`"
                      :style="blockTextStyle(block)"
                      placeholder="输入标题，Enter 后继续写正文"
                      @focus="setActiveFormatBlock(block)"
                      @keydown="onHeadingKeydown(section, blockIndex, $event)"
                    />
                  </div>
                </template>

                <textarea
                  v-else-if="block.type === 'notebook' || block.type === 'paragraph'"
                  v-model="block.text"
                  :class="block.type === 'notebook' ? 'note-notebook' : 'note-paragraph'"
                  :style="blockTextStyle(block)"
                  rows="1"
                  @focus="setActiveFormatBlock(block)"
                  @input="onParagraphInput(section, block, blockIndex, $event)"
                  @keydown="onParagraphKeydown(section, block, blockIndex, $event)"
                />

                <div v-else-if="block.type === 'callout'" class="note-callout" :class="`variant-${block.variant}`">
                  <div class="note-callout-head">
                    <select v-model="block.variant" aria-label="高亮块类型">
                      <option value="note">提示</option>
                      <option value="info">信息</option>
                      <option value="warning">警告</option>
                      <option value="success">完成</option>
                      <option value="danger">重要</option>
                    </select>
                    <input v-model="block.title" placeholder="高亮块标题" />
                  </div>
                  <textarea
                    v-model="block.text"
                    rows="1"
                    :style="blockTextStyle(block)"
                    placeholder="写下需要强调的内容"
                    @focus="setActiveFormatBlock(block)"
                    @keydown.tab.prevent="insertTwoSpaces(block, 'text', $event)"
                    @input="autoSizeTextControl($event, 28, 800)"
                  />
                </div>

                <div v-else-if="block.type === 'code'" class="note-code">
                  <div class="note-code-head">
                    <input v-model="block.filename" placeholder="文件名（可选）" />
                    <select v-model="block.language" aria-label="代码语言">
                      <option v-for="language in codeLanguages" :key="language.value" :value="language.value">
                        {{ language.label }}
                      </option>
                    </select>
                  </div>
                  <div class="note-code-grid">
                    <textarea
                      v-model="block.code"
                      spellcheck="false"
                      placeholder="粘贴代码…"
                      @keydown.tab.prevent="insertTwoSpaces(block, 'code', $event)"
                      @input="autoSizeTextControl($event, 72, 520)"
                    />
                    <pre><code :class="`language-${block.language}`" v-html="highlightCode(block.code, block.language)" /></pre>
                  </div>
                </div>

                <div v-else-if="block.type === 'table'" class="note-table-editor">
                  <div class="note-table-actions">
                    <button type="button" @click="addRow(block)">＋ 行</button>
                    <button type="button" @click="addColumn(block)">＋ 列</button>
                  </div>
                  <div class="note-table-scroll">
                    <table>
                      <thead>
                        <tr>
                          <th v-for="(column, columnIndex) in block.columns" :key="columnIndex">
                            <input v-model="block.columns[columnIndex]" />
                            <button type="button" title="删除列" @click="removeColumn(block, columnIndex)">×</button>
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="(row, rowIndex) in block.rows" :key="rowIndex">
                          <td v-for="(cell, columnIndex) in row" :key="columnIndex">
                            <input v-model="block.rows[rowIndex][columnIndex]" />
                          </td>
                          <th class="row-action">
                            <button type="button" title="删除行" @click="removeRow(block, rowIndex)">×</button>
                          </th>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </div>

                <div v-else-if="block.type === 'list'" class="note-list-block">
                  <div class="note-list-style">
                    <button v-for="style in listStyles" :key="style.value" type="button" :class="{ active: block.style === style.value }" @click="block.style = style.value">
                      {{ style.label }}
                    </button>
                  </div>
                  <div v-for="(item, itemIndex) in block.items" :key="item.id" class="note-list-item">
                    <input v-if="block.style === 'todo'" v-model="item.done" type="checkbox" />
                    <span v-else>{{ block.style === 'number' ? `${itemIndex + 1}.` : '•' }}</span>
                    <input
                      v-model="item.text"
                      type="text"
                      placeholder="列表项目"
                      @keydown.tab.prevent="insertTwoSpaces(item, 'text', $event)"
                    />
                    <button type="button" @click="block.items.splice(itemIndex, 1)">×</button>
                  </div>
                  <button type="button" class="note-inline-add" @click="addListItem(block)">＋ 添加项目</button>
                </div>

                <div v-else-if="block.type === 'quote'" class="note-quote">
                  <textarea
                    v-model="block.text"
                    rows="1"
                    :style="blockTextStyle(block)"
                    placeholder="引用内容"
                    @focus="setActiveFormatBlock(block)"
                    @keydown.tab.prevent="insertTwoSpaces(block, 'text', $event)"
                    @input="autoSizeTextControl($event, 28, 800)"
                  />
                  <input v-model="block.source" placeholder="来源（可选）" />
                </div>

                <div v-else-if="block.type === 'image'" class="note-image-block">
                  <input v-model="block.url" placeholder="图片 URL" />
                  <input v-model="block.alt" placeholder="图片描述" />
                  <input v-model="block.caption" placeholder="图片说明" />
                  <img v-if="block.url" :src="block.url" :alt="block.alt" />
                </div>

                <div v-else-if="block.type === 'divider'" class="note-divider"><span>DIVIDER</span></div>
              </div>
            </article>

          </section>
        </div>

        <footer class="note-editor-foot">
          <div>
            <span>最后更新 {{ formatTime(currentNote.updated_at) }}</span>
            <span>版本 {{ currentNote.revision }}</span>
          </div>
          <span class="note-foot-hint">输入 / 插入内容 · * + 空格生成标题 · Tab 缩进两格 · 主 Agent 可直接查找笔记</span>
        </footer>
      </main>

      <main v-else class="note-editor note-editor-empty">
        <span class="note-empty-mark">N</span>
        <strong>{{ notesLoading ? '正在读取笔记…' : '选择一篇笔记开始整理' }}</strong>
        <p v-if="!notesLoading">Agent 只会读取你明确带入的私有笔记，并保留生成文章时的来源版本。</p>
        <button v-if="!notesLoading" type="button" @click="newNoteOpen = true">新建第一篇笔记</button>
      </main>
    </div>

    <Teleport to="body">
      <Transition name="note-agent-pop">
        <aside v-if="noteAgentOpen && currentNote" class="note-agent-popover" aria-label="笔记 Agent">
        <header>
          <span class="note-agent-orbit">✦</span>
          <span>
            <strong>笔记 Agent</strong>
            <small>{{ currentNote.title }}</small>
          </span>
          <button type="button" @click="closeNoteAgent">×</button>
        </header>
        <div class="note-agent-quick">
          <button type="button" @click="sendNoteAgent('根据当前笔记，帮我找出还缺少哪些资料或证据。')">查缺口</button>
          <button type="button" @click="sendNoteAgent('基于当前笔记，帮我找能用于整理博客的相关素材和观点。')">找素材</button>
          <button type="button" @click="sendNoteAgent('根据当前笔记内容，给我一个适合博客发布的结构提案。')">理结构</button>
        </div>
        <div
          ref="noteAgentFeedRef"
          class="note-agent-feed"
          :class="{ 'is-streaming': noteAgentBusy }"
          @scroll.passive="handleNoteAgentFeedScroll"
          @wheel.passive="handleNoteAgentFeedWheel"
        >
          <div v-if="!noteAgentMessages.length" class="note-agent-empty">
            <strong>围绕当前笔记协作</strong>
            <small>它是只读助手，可读取当前笔记、博客和素材，不会直接改动文章。</small>
          </div>
          <article v-for="message in noteAgentMessages" :key="message.id" :class="`role-${message.role}`">
            <span>{{ message.role === 'user' ? '你' : 'Agent' }}</span>
            <div v-html="renderAgentMessage(message.content)" />
          </article>
          <div v-if="noteAgentActivity" class="note-agent-activity">
            <i />
            {{ noteAgentActivity }}
          </div>
        </div>
        <div v-if="noteAgentConfirmation" class="note-agent-confirmation">
          <strong>{{ noteAgentLocalAccessAction ? 'Agent 请求读取本地文件' : 'Agent 请求修改当前笔记' }}</strong>
          <span>
            {{ noteAgentLocalAccessAction
              ? (noteAgentLocalAccessAction.args?.path || '本地路径') + ' · 只读'
              : noteAgentConfirmation.actions.map(action => TOOL_NAMES[action.tool] || action.tool).join('、') }}
          </span>
          <div>
            <button
              v-if="noteAgentLocalAccessAction"
              type="button"
              :disabled="noteAgentConfirming"
              @click="resolveNoteAgentConfirmation('approve', 'task')"
            >
              仅本次任务
            </button>
            <button
              v-if="noteAgentLocalAccessAction"
              type="button"
              :disabled="noteAgentConfirming"
              @click="resolveNoteAgentConfirmation('approve', 'always')"
            >
              以后都允许
            </button>
            <button
              v-else
              type="button"
              :disabled="noteAgentConfirming"
              @click="resolveNoteAgentConfirmation('approve')"
            >
              允许修改
            </button>
            <button type="button" :disabled="noteAgentConfirming" @click="resolveNoteAgentConfirmation('reject')">
              拒绝
            </button>
          </div>
        </div>
        <form class="note-agent-compose" @submit.prevent="sendNoteAgent(noteAgentInput)">
          <textarea
            v-model="noteAgentInput"
            rows="2"
            placeholder="例如：帮我从博客里找三篇能补充这篇笔记的文章"
            @keydown.enter.exact.prevent="sendNoteAgent(noteAgentInput)"
          />
          <button type="submit" :disabled="noteAgentBusy || !noteAgentInput.trim()">
            {{ noteAgentBusy ? '思考中' : '发送' }}
          </button>
        </form>
        </aside>
      </Transition>
    </Teleport>

    <Teleport to="body">
      <Transition name="note-slash">
        <div
          v-if="slashMenu.open"
          class="note-slash-menu"
          :style="{ left: `${slashMenu.left}px`, top: `${slashMenu.top}px` }"
        >
          <header>插入内容块</header>
          <button
            v-for="(option, index) in filteredSlashOptions"
            :key="option.value"
            type="button"
            :class="{ active: index === slashMenu.index }"
            @mouseenter="setSlashIndex(index)"
            @mousedown.prevent="applySlashOption(option.value)"
          >
            <span>{{ option.mark }}</span>
            <strong>{{ option.label }}</strong>
            <small>{{ option.description }}</small>
          </button>
        </div>
      </Transition>
    </Teleport>

    <Transition name="note-modal">
      <div v-if="newNoteOpen" class="note-modal" @click.self="newNoteOpen = false">
        <section class="note-template-panel">
          <header>
            <div>
              <span class="eyebrow">NEW NOTE</span>
              <h2>选择笔记模板</h2>
              <p>模板只决定章节结构，之后仍可以自由增删章节和内容块。</p>
            </div>
            <button type="button" @click="newNoteOpen = false">×</button>
          </header>
          <div class="note-template-grid">
            <button
              v-for="template in templates"
              :key="template.id"
              type="button"
              :class="[`accent-${template.accent}`, { selected: selectedTemplateId === template.id }]"
              @click="selectedTemplateId = template.id"
            >
              <span>{{ template.name.slice(0, 1) }}</span>
              <strong>{{ template.name }}</strong>
              <small>{{ template.description }}</small>
              <i>{{ template.sections.length }} 个章节</i>
            </button>
          </div>
          <label class="note-new-title">标题<input v-model="newNoteTitle" maxlength="200" placeholder="未命名笔记" /></label>
          <footer>
            <span>{{ createError }}</span>
            <button type="button" :disabled="creatingNote" @click="createNewNote">
              {{ creatingNote ? '创建中…' : '创建笔记' }}
            </button>
          </footer>
        </section>
      </div>
    </Transition>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { getToken, getUser } from '@lib/auth';
import { deleteStoredDraft, getStoredDraft, putStoredDraft } from '@lib/draftStorage';
import { fetchEventSource } from '@microsoft/fetch-event-source';
import DOMPurify from 'dompurify';
import { marked } from 'marked';
import { TOOL_NAMES } from '@lib/toolNames';
import Prism from 'prismjs';
import 'prismjs/components/prism-json';
import 'prismjs/components/prism-python';
import 'prismjs/components/prism-typescript';
import 'prismjs/components/prism-bash';
import 'prismjs/components/prism-sql';
import 'prismjs/components/prism-markdown';
import 'prismjs/components/prism-yaml';

type BlockType = 'notebook' | 'heading' | 'paragraph' | 'callout' | 'code' | 'table' | 'list' | 'quote' | 'divider' | 'image';
type SaveState = 'idle' | 'dirty' | 'saving' | 'saved' | 'error' | 'conflict';

interface NoteTemplate {
  id: string;
  name: string;
  description: string;
  accent: string;
  sections: { id: string; title: string }[];
}

interface NoteSummary {
  id: string;
  title: string;
  template_id: string;
  folder_id: number | null;
  summary: string;
  tags: string[];
  revision: number;
  updated_at: string;
}

interface NoteBlock {
  id: string;
  type: BlockType;
  [key: string]: any;
}

interface NoteSection {
  id: string;
  title: string;
  blocks: NoteBlock[];
}

interface NoteDetail extends NoteSummary {
  content: { version: number; sections: NoteSection[] };
  markdown: string;
}

interface LocalNoteDraft {
  baseRevision: number;
  savedAt: number;
  title: string;
  tags: string[];
  folder_id: number | null;
  content: { version: number; sections: NoteSection[] };
}

interface NoteFolderView {
  id: number;
  name: string;
  count: number;
}

interface NoteAgentMessage {
  id: number;
  role: 'user' | 'assistant';
  content: string;
}

const templates = ref<NoteTemplate[]>([]);
const notes = ref<NoteSummary[]>([]);
const currentNote = ref<NoteDetail | null>(null);
const noteSearch = ref('');
const notesLoading = ref(false);
const notesError = ref('');
const notesTotal = ref(0);
const notesHasMore = ref(false);
const notesOverview = ref<{ total: number; unfiled: number; folders: NoteFolderView[] }>({
  total: 0,
  unfiled: 0,
  folders: [],
});
const selectedFolder = ref<'all' | 'unfiled' | number>('all');
const folderCreating = ref(false);
const newFolderName = ref('');
const folderInputRef = ref<HTMLInputElement>();
const selectedTemplateId = ref('free');
const newNoteOpen = ref(false);
const newNoteTitle = ref('');
const creatingNote = ref(false);
const createError = ref('');
const activeSectionId = ref('');
const selectedBlockId = ref('');
const activeFormatBlockId = ref('');
const saving = ref(false);
const saveState = ref<SaveState>('idle');
const conflict = ref(false);
const localRecovery = ref<LocalNoteDraft | null>(null);
const noteTagsText = ref('');
const slashMenu = ref<{
  open: boolean;
  mode: 'convert' | 'insert';
  section: NoteSection | null;
  blockIndex: number;
  left: number;
  top: number;
  query: string;
  index: number;
}>({
  open: false,
  mode: 'insert',
  section: null,
  blockIndex: -1,
  left: 0,
  top: 0,
  query: '',
  index: 0,
});
const noteAgentOpen = ref(false);
const noteAgentInput = ref('');
const noteAgentBusy = ref(false);
const noteAgentActivity = ref('');
const noteAgentConfirmation = ref<{
  confirmationId: string;
  actions: { callId: string; tool: string; args?: Record<string, unknown> }[];
} | null>(null);
const noteAgentLocalAccessAction = computed(() => (
  noteAgentConfirmation.value?.actions.find(
    action => action.tool === 'request_local_file_access',
  ) || null
));
const noteAgentConfirming = ref(false);
const noteAgentMessages = ref<NoteAgentMessage[]>([]);
const noteAgentFeedRef = ref<HTMLElement>();
const noteAgentFeedFollowing = ref(true);
let noteAgentSessionId = '';
let noteAgentAbort: AbortController | null = null;
let noteAgentMessageId = 1;
let noteAgentNoteChanged = false;
let loadSequence = 0;
let searchTimer: number | null = null;
let saveTimer: number | null = null;
let localSaveTimer: number | null = null;
let hydrating = true;
let lastSavedFingerprint = '';

const blockOptions = [
  { value: 'paragraph', label: '正文', mark: '¶', description: '延续当前正文流' },
  { value: 'heading', label: '标题', mark: 'H', description: '插入可调整级别的标题' },
  { value: 'callout', label: '高亮块', mark: '!', description: '提示、警告或重要说明' },
  { value: 'code', label: '代码块', mark: '</>', description: '语法高亮代码' },
  { value: 'table', label: '表格', mark: '▦', description: '插入可编辑表格' },
  { value: 'list', label: '列表', mark: '≡', description: '项目、编号或待办' },
  { value: 'quote', label: '引用', mark: '“', description: '引用与来源' },
  { value: 'image', label: '图片', mark: '▧', description: 'URL 图片与说明' },
  { value: 'divider', label: '分隔线', mark: '—', description: '分隔章节内容' },
] as const;

const filteredSlashOptions = computed(() => {
  const query = slashMenu.value.query.toLowerCase();
  if (!query) return blockOptions;
  return blockOptions.filter(option => (
    option.label.toLowerCase().includes(query)
    || option.value.includes(query)
    || option.description.includes(query)
  ));
});

const listStyles = [
  { value: 'bullet', label: '项目' },
  { value: 'number', label: '编号' },
  { value: 'todo', label: '待办' },
] as const;

const codeLanguages = [
  { value: 'text', label: '纯文本' },
  { value: 'javascript', label: 'JavaScript' },
  { value: 'typescript', label: 'TypeScript' },
  { value: 'python', label: 'Python' },
  { value: 'json', label: 'JSON' },
  { value: 'bash', label: 'Shell' },
  { value: 'sql', label: 'SQL' },
  { value: 'markdown', label: 'Markdown' },
  { value: 'yaml', label: 'YAML' },
] as const;

const fontSizes = [10, 12, 14, 16, 18, 22, 28, 32, 40, 48];
const textColors = ['#343b4e', '#5b7bff', '#247e64', '#bf4f55', '#bd7b18', '#8757d4'];

const activeFormatBlock = computed<NoteBlock | null>(() => {
  if (!activeFormatBlockId.value) return null;
  for (const section of currentNote.value?.content.sections || []) {
    const block = section.blocks.find(item => item.id === activeFormatBlockId.value);
    if (block && isFormattableBlock(block)) {
      return block;
    }
  }
  return null;
});

const saveLabel = computed(() => ({
  idle: '未修改',
  dirty: '等待自动保存…',
  saving: '正在保存…',
  saved: '已保存到服务器',
  error: '保存失败',
  conflict: '版本冲突',
}[saveState.value]));

function userId(): number {
  return getUser()?.id || 0;
}

function authHeaders(json = false): Record<string, string> {
  return {
    ...(json ? { 'Content-Type': 'application/json' } : {}),
    token: getToken() || '',
  };
}

async function readPayload(response: Response) {
  const payload = await response.json();
  if (!response.ok || payload.code !== '200') {
    const error = new Error(payload.detail || payload.msg || '请求失败') as Error & { status?: number };
    error.status = response.status;
    throw error;
  }
  return payload;
}

function templateName(id: string): string {
  return templates.value.find(item => item.id === id)?.name || '自由笔记';
}

function templateAccent(id: string): string {
  return templates.value.find(item => item.id === id)?.accent || 'indigo';
}

function formatTime(value: string): string {
  if (!value) return '刚刚';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '刚刚';
  return new Intl.DateTimeFormat('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

function noteFingerprint(note: NoteDetail | null): string {
  if (!note) return '';
  return JSON.stringify({
    title: note.title,
    tags: noteTagsText.value,
    folder_id: note.folder_id,
    content: note.content,
  });
}

function localDraftKey(noteId: string): string {
  return `ray:note-draft:v1:${userId()}:${noteId}`;
}

async function loadTemplates() {
  try {
    const payload = await readPayload(await fetch('/api/notes/templates', {
      headers: authHeaders(),
      cache: 'no-store',
    }));
    templates.value = payload.data || [];
  } catch {
    templates.value = [];
  }
}

async function loadFolders() {
  try {
    const payload = await readPayload(await fetch('/api/notes/folders', {
      headers: authHeaders(),
      cache: 'no-store',
    }));
    notesOverview.value = payload.data || { total: 0, unfiled: 0, folders: [] };
  } catch {
    notesOverview.value = { total: 0, unfiled: 0, folders: [] };
  }
}

function selectFolder(folder: 'all' | 'unfiled' | number) {
  selectedFolder.value = folder;
  void loadNotes(true);
}

function startFolderCreate() {
  folderCreating.value = true;
  nextTick(() => folderInputRef.value?.focus());
}

async function createFolder() {
  const name = newFolderName.value.trim();
  if (!name) return;
  try {
    await readPayload(await fetch('/api/notes/folders', {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({ name }),
    }));
    newFolderName.value = '';
    folderCreating.value = false;
    await loadFolders();
  } catch (error) {
    notesError.value = error instanceof Error ? error.message : '文件夹创建失败';
  }
}

async function renameFolder(folder: NoteFolderView) {
  const name = window.prompt('重命名文件夹', folder.name)?.trim();
  if (!name || name === folder.name) return;
  try {
    await readPayload(await fetch(`/api/notes/folders/${folder.id}`, {
      method: 'PUT',
      headers: authHeaders(true),
      body: JSON.stringify({ name }),
    }));
    await loadFolders();
  } catch (error) {
    notesError.value = error instanceof Error ? error.message : '文件夹重命名失败';
  }
}

async function removeFolder(folder: NoteFolderView) {
  if (!window.confirm(`删除文件夹「${folder.name}」？其中笔记会移到未分类，不会被删除。`)) return;
  try {
    await readPayload(await fetch(`/api/notes/folders/${folder.id}`, {
      method: 'DELETE',
      headers: authHeaders(),
    }));
    if (selectedFolder.value === folder.id) selectedFolder.value = 'unfiled';
    if (currentNote.value?.folder_id === folder.id) currentNote.value.folder_id = null;
    await Promise.all([loadFolders(), loadNotes(true)]);
  } catch (error) {
    notesError.value = error instanceof Error ? error.message : '文件夹删除失败';
  }
}

async function loadNotes(reset = true) {
  const requestId = ++loadSequence;
  const offset = reset ? 0 : notes.value.length;
  const params = new URLSearchParams({ limit: '30', offset: String(offset) });
  if (noteSearch.value.trim()) params.set('query', noteSearch.value.trim());
  if (selectedFolder.value === 'unfiled') params.set('unfiled', 'true');
  else if (typeof selectedFolder.value === 'number') params.set('folder_id', String(selectedFolder.value));
  notesLoading.value = true;
  notesError.value = '';
  try {
    const payload = await readPayload(await fetch(`/api/notes?${params}`, {
      headers: authHeaders(),
      cache: 'no-store',
    }));
    if (requestId !== loadSequence) return;
    const page = payload.data || {};
    notes.value = reset ? (page.items || []) : [...notes.value, ...(page.items || [])];
    notesTotal.value = Number(page.total) || 0;
    notesHasMore.value = Boolean(page.has_more);
    if (selectedFolder.value === 'all' && !noteSearch.value.trim()) {
      notesOverview.value = { ...notesOverview.value, total: page.total || 0 };
    }
    if (!currentNote.value && notes.value.length) void selectNote(notes.value[0].id);
  } catch (error) {
    if (requestId === loadSequence) {
      notesError.value = error instanceof Error ? error.message : '笔记读取失败';
    }
  } finally {
    if (requestId === loadSequence) notesLoading.value = false;
  }
}

function normalizeNotebookBlocks(note: NoteDetail): boolean {
  let changed = false;
  note.content.sections.forEach(section => {
    section.blocks = section.blocks.map(block => {
      if (block.type === 'notebook') {
        changed = true;
        return { ...block, type: 'paragraph' };
      }
      return block;
    });
    if (!section.blocks.length) {
      section.blocks.push({ id: `paragraph_${crypto.randomUUID()}`, type: 'paragraph', text: '' });
      changed = true;
    }
  });
  return changed;
}

function isFormattableBlock(block: NoteBlock): boolean {
  return ['notebook', 'paragraph', 'heading', 'callout', 'quote'].includes(block.type);
}

function formatBlockLabel(block: NoteBlock): string {
  if (block.type === 'heading') return `标题 H${block.level || 2} · 整块`;
  if (block.type === 'callout') return '高亮内容 · 整块';
  if (block.type === 'quote') return '引用内容 · 整块';
  return '正文 · 整段';
}

function resizeNoteControl(textarea: HTMLTextAreaElement) {
  const styles = window.getComputedStyle(textarea);
  const minimum = Number.parseFloat(styles.minHeight) || 24;
  const maximum = Number.parseFloat(styles.maxHeight);
  const limit = Number.isFinite(maximum) && maximum > minimum ? maximum : 1600;
  textarea.style.height = 'auto';
  const contentHeight = Math.max(minimum, textarea.scrollHeight);
  textarea.style.height = `${Math.min(limit, contentHeight)}px`;
  textarea.style.overflowY = contentHeight > limit ? 'auto' : 'hidden';
}

function resizeNotebookEditors() {
  document.querySelectorAll<HTMLTextAreaElement>([
    '.note-notebook',
    '.note-paragraph',
    '.note-callout textarea',
    '.note-quote textarea',
    '.note-code-grid textarea',
  ].join(', '))
    .forEach(textarea => {
      resizeNoteControl(textarea);
    });
}

function applyLoadedNote(note: NoteDetail) {
  hydrating = true;
  const migrated = normalizeNotebookBlocks(note);
  currentNote.value = note;
  noteTagsText.value = note.tags.join(', ');
  activeSectionId.value = note.content.sections[0]?.id || '';
  conflict.value = false;
  saveState.value = 'saved';
  lastSavedFingerprint = noteFingerprint(note);
  noteAgentSessionId = '';
  noteAgentMessages.value = [];
  noteAgentActivity.value = '';
  noteAgentAbort?.abort();
  noteAgentAbort = null;
  noteAgentBusy.value = false;
  nextTick(() => {
    hydrating = false;
    resizeNotebookEditors();
    if (migrated) schedulePersistence();
  });
}

async function selectNote(noteId: string) {
  if (currentNote.value?.id === noteId) return;
  if (currentNote.value && noteFingerprint(currentNote.value) !== lastSavedFingerprint) {
    const saved = await saveCurrent(false);
    if (!saved) return;
  }
  notesLoading.value = true;
  try {
    const payload = await readPayload(await fetch(`/api/notes/${encodeURIComponent(noteId)}`, {
      headers: authHeaders(),
      cache: 'no-store',
    }));
    const note = payload.data as NoteDetail;
    applyLoadedNote(note);
    localRecovery.value = null;
    const local = await getStoredDraft<LocalNoteDraft>(localDraftKey(note.id));
    if (
      local
      && local.baseRevision === note.revision
      && JSON.stringify({
        title: local.title,
        tags: local.tags,
        folder_id: local.folder_id,
        content: local.content,
      }) !== JSON.stringify({
        title: note.title,
        tags: note.tags,
        folder_id: note.folder_id,
        content: note.content,
      })
    ) {
      localRecovery.value = local;
    } else if (local) {
      await deleteStoredDraft(localDraftKey(note.id));
    }
  } catch (error) {
    notesError.value = error instanceof Error ? error.message : '笔记读取失败';
  } finally {
    notesLoading.value = false;
  }
}

function newBlock(type: BlockType): NoteBlock {
  const id = `${type}_${crypto.randomUUID()}`;
  if (type === 'notebook') return { id, type, text: '' };
  if (type === 'heading') return { id, type, level: 2, text: '' };
  if (type === 'paragraph') return { id, type, text: '' };
  if (type === 'callout') return { id, type, variant: 'note', title: '', text: '' };
  if (type === 'code') return { id, type, language: 'text', filename: '', code: '' };
  if (type === 'table') return { id, type, columns: ['列 1', '列 2'], rows: [['', '']] };
  if (type === 'list') return { id, type, style: 'bullet', items: [{ id: `item_${crypto.randomUUID()}`, text: '', done: false }] };
  if (type === 'quote') return { id, type, text: '', source: '' };
  if (type === 'image') return { id, type, url: '', alt: '', caption: '' };
  return { id, type };
}

function positionSlashMenu(anchor: HTMLElement) {
  const rect = anchor.getBoundingClientRect();
  const menuHeight = 410;
  const left = Math.min(Math.max(rect.left, 12), window.innerWidth - 330);
  const top = rect.bottom + 8 + menuHeight > window.innerHeight
    ? Math.max(12, rect.top - menuHeight - 8)
    : rect.bottom + 8;
  slashMenu.value.left = left;
  slashMenu.value.top = top;
}

function onParagraphInput(
  section: NoteSection,
  block: NoteBlock,
  blockIndex: number,
  event: Event,
) {
  resizeNotebookEditors();
  const text = (event.target as HTMLTextAreaElement).value;
  if (!text.startsWith('/')) {
    if (slashMenu.value.section === section && slashMenu.value.blockIndex === blockIndex) {
      slashMenu.value.open = false;
    }
    return;
  }
  positionSlashMenu(event.target as HTMLElement);
  slashMenu.value = {
    ...slashMenu.value,
    open: true,
    mode: 'convert',
    section,
    blockIndex,
    query: text.slice(1),
    index: 0,
  };
}

function onParagraphKeydown(
  section: NoteSection,
  block: NoteBlock,
  blockIndex: number,
  event: KeyboardEvent,
) {
  if (event.key === 'Tab' && !event.shiftKey) {
    event.preventDefault();
    insertTwoSpaces(block, 'text', event);
    return;
  }
  if (event.key === ' ' && /^\*{1,4}$/.test(block.text)) {
    event.preventDefault();
    const level = block.text.length;
    const replacement: NoteBlock = {
      id: `heading_${crypto.randomUUID()}`,
      type: 'heading',
      level,
      text: '',
    };
    section.blocks.splice(blockIndex, 1, replacement);
    slashMenu.value.open = false;
    nextTick(() => focusBlock(replacement.id));
    return;
  }
  if (!slashMenu.value.open || slashMenu.value.section !== section || slashMenu.value.blockIndex !== blockIndex) {
    return;
  }
  if (event.key === 'Escape') {
    event.preventDefault();
    slashMenu.value.open = false;
    return;
  }
  if (event.key === 'ArrowDown') {
    event.preventDefault();
    setSlashIndex(Math.min(
      slashMenu.value.index + 1,
      Math.max(0, filteredSlashOptions.value.length - 1),
    ));
    return;
  }
  if (event.key === 'ArrowUp') {
    event.preventDefault();
    setSlashIndex(Math.max(slashMenu.value.index - 1, 0));
    return;
  }
  if (event.key === 'Enter') {
    event.preventDefault();
    const option = filteredSlashOptions.value[slashMenu.value.index];
    if (option) void applySlashOption(option.value);
  }
}

function setSlashIndex(index: number) {
  const maxIndex = Math.max(0, filteredSlashOptions.value.length - 1);
  slashMenu.value.index = Math.min(Math.max(index, 0), maxIndex);
  nextTick(() => {
    document.querySelector<HTMLElement>('.note-slash-menu button.active')
      ?.scrollIntoView({ block: 'nearest' });
  });
}

async function applySlashOption(type: BlockType) {
  const menu = slashMenu.value;
  if (!menu.section) return;
  const block = newBlock(type);
  if (menu.mode === 'insert' || menu.blockIndex < 0) {
    menu.section.blocks.push(block);
  } else {
    menu.section.blocks.splice(menu.blockIndex, 1, block);
  }
  slashMenu.value.open = false;
  await nextTick();
  focusBlock(block.id);
}

function focusBlock(blockId: string) {
  const root = document.querySelector(`[data-block-id="${blockId}"]`);
  const target = root?.querySelector<HTMLElement>('textarea, input:not([type="checkbox"]), select');
  target?.focus();
}

function removeBlock(section: NoteSection, index: number) {
  const removedId = section.blocks[index]?.id;
  if (selectedBlockId.value === removedId) selectedBlockId.value = '';
  if (activeFormatBlockId.value === removedId) activeFormatBlockId.value = '';
  section.blocks.splice(index, 1);
  selectedBlockId.value = '';
}

function setActiveFormatBlock(block: NoteBlock) {
  activeFormatBlockId.value = block.id;
}

function activateFormatContext(block: NoteBlock) {
  if (isFormattableBlock(block)) setActiveFormatBlock(block);
  else activeFormatBlockId.value = '';
}

function blockTextStyle(block: NoteBlock): Record<string, string> {
  return {
    ...(block.fontSize ? { fontSize: `${block.fontSize}px` } : {}),
    ...(block.color ? { color: block.color } : {}),
    ...(block.bold ? { fontWeight: '800' } : {}),
    ...(block.italic ? { fontStyle: 'italic' } : {}),
    ...(block.underline ? { textDecoration: 'underline' } : {}),
    ...(block.align ? { textAlign: block.align } : {}),
  };
}

function toggleBlockFormat(key: 'bold' | 'italic' | 'underline') {
  if (!activeFormatBlock.value) return;
  activeFormatBlock.value[key] = !activeFormatBlock.value[key];
  nextTick(resizeNotebookEditors);
}

function setBlockFontSize(value: string) {
  if (!activeFormatBlock.value) return;
  if (value) activeFormatBlock.value.fontSize = Number(value);
  else delete activeFormatBlock.value.fontSize;
  nextTick(resizeNotebookEditors);
}

function setBlockColor(color: string) {
  if (!activeFormatBlock.value) return;
  activeFormatBlock.value.color = color;
  nextTick(resizeNotebookEditors);
}

function setBlockAlign(align: 'left' | 'center' | 'right') {
  if (!activeFormatBlock.value) return;
  activeFormatBlock.value.align = align;
  nextTick(resizeNotebookEditors);
}

function clearBlockFormat() {
  const block = activeFormatBlock.value;
  if (!block) return;
  delete block.fontSize;
  delete block.color;
  delete block.bold;
  delete block.italic;
  delete block.underline;
  delete block.align;
  nextTick(resizeNotebookEditors);
}

function autoSizeTextControl(event: Event, minimum = 28, maximum = 800) {
  const textarea = event.target as HTMLTextAreaElement;
  const styles = window.getComputedStyle(textarea);
  const cssMinimum = Number.parseFloat(styles.minHeight);
  const cssMaximum = Number.parseFloat(styles.maxHeight);
  const effectiveMinimum = Math.max(
    Number.isFinite(cssMinimum) ? cssMinimum : 0,
    minimum,
  );
  const effectiveMaximum = Number.isFinite(cssMaximum) && cssMaximum > effectiveMinimum
    ? Math.min(maximum, cssMaximum)
    : maximum;
  textarea.style.height = 'auto';
  const contentHeight = Math.max(effectiveMinimum, textarea.scrollHeight);
  textarea.style.height = `${Math.min(effectiveMaximum, contentHeight)}px`;
  textarea.style.overflowY = contentHeight > effectiveMaximum ? 'auto' : 'hidden';
}

function insertTwoSpaces(target: Record<string, any>, field: string, event: KeyboardEvent) {
  const input = event.currentTarget as HTMLInputElement | HTMLTextAreaElement;
  const start = input.selectionStart ?? input.value.length;
  const end = input.selectionEnd ?? start;
  const value = input.value;
  const nextValue = `${value.slice(0, start)}  ${value.slice(end)}`;
  target[field] = nextValue;
  nextTick(() => {
    input.value = nextValue;
    input.setSelectionRange(start + 2, start + 2);
    if (input instanceof HTMLTextAreaElement) resizeNoteControl(input);
  });
}

function selectBlock(blockId: string, event: MouseEvent) {
  selectedBlockId.value = blockId;
  (event.currentTarget as HTMLElement)
    .closest<HTMLElement>('.note-block')
    ?.focus();
}

function onHeadingKeydown(section: NoteSection, blockIndex: number, event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.isComposing) return;
  event.preventDefault();
  const paragraph = newBlock('paragraph') as NoteBlock;
  section.blocks.splice(blockIndex + 1, 0, paragraph);
  selectedBlockId.value = paragraph.id;
  nextTick(() => focusBlock(paragraph.id));
}

function onBlockKeydown(
  section: NoteSection,
  blockIndex: number,
  event: KeyboardEvent,
) {
  const block = section.blocks[blockIndex];
  const formatShortcut = (event.ctrlKey || event.metaKey)
    && !event.altKey
    && ['b', 'i', 'u'].includes(event.key.toLowerCase());
  if (formatShortcut && block && isFormattableBlock(block)) {
    event.preventDefault();
    setActiveFormatBlock(block);
    if (event.key.toLowerCase() === 'b') toggleBlockFormat('bold');
    if (event.key.toLowerCase() === 'i') toggleBlockFormat('italic');
    if (event.key.toLowerCase() === 'u') toggleBlockFormat('underline');
    return;
  }
  if (event.key === 'Escape') {
    selectedBlockId.value = '';
    return;
  }
  if (event.key !== 'Delete' || event.isComposing) return;
  const active = document.activeElement as HTMLElement | null;
  const isEditingControl = Boolean(active?.matches('input, textarea, select'));
  const activeControlEmpty = Boolean(
    active
    && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA')
    && !String((active as HTMLInputElement | HTMLTextAreaElement).value || '').trim(),
  );
  if (
    isEditingControl
    && !activeControlEmpty
    && !(event.ctrlKey || event.metaKey)
  ) {
    return;
  }
  event.preventDefault();
  const sectionStillExists = currentNote.value?.content.sections.includes(section);
  if (!sectionStillExists) return;
  if (section.blocks.length <= 1) {
    const replacement = newBlock('paragraph');
    section.blocks.splice(0, 1, replacement);
    selectedBlockId.value = replacement.id;
    nextTick(() => focusBlock(replacement.id));
    return;
  }
  removeBlock(section, blockIndex);
}

function moveBlock(section: NoteSection, index: number, direction: number) {
  const target = index + direction;
  if (target < 0 || target >= section.blocks.length) return;
  const [block] = section.blocks.splice(index, 1);
  section.blocks.splice(target, 0, block);
}

function duplicateBlock(section: NoteSection, index: number) {
  const block = JSON.parse(JSON.stringify(section.blocks[index])) as NoteBlock;
  block.id = `${block.type}_${crypto.randomUUID()}`;
  if (block.items) {
    block.items = block.items.map((item: any) => ({
      ...item,
      id: `item_${crypto.randomUUID()}`,
    }));
  }
  section.blocks.splice(index + 1, 0, block);
}

function addSection() {
  if (!currentNote.value) return;
  const id = `section_${crypto.randomUUID()}`;
  currentNote.value.content.sections.push({
    id,
    title: '新章节',
    blocks: [newBlock('paragraph')],
  });
  activeSectionId.value = id;
  nextTick(() => scrollToSection(id));
}

function removeSection(index: number) {
  if (!currentNote.value || currentNote.value.content.sections.length <= 1) return;
  currentNote.value.content.sections.splice(index, 1);
}

function scrollToSection(id: string) {
  activeSectionId.value = id;
  document.getElementById(`note-section-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function addListItem(block: NoteBlock) {
  block.items.push({ id: `item_${crypto.randomUUID()}`, text: '', done: false });
}

function addRow(block: NoteBlock) {
  block.rows.push(block.columns.map(() => ''));
}

function removeRow(block: NoteBlock, index: number) {
  block.rows.splice(index, 1);
}

function addColumn(block: NoteBlock) {
  block.columns.push(`列 ${block.columns.length + 1}`);
  block.rows.forEach((row: string[]) => row.push(''));
}

function removeColumn(block: NoteBlock, index: number) {
  if (block.columns.length <= 1) return;
  block.columns.splice(index, 1);
  block.rows.forEach((row: string[]) => row.splice(index, 1));
}

function blockMark(type: BlockType): string {
  return ({
    heading: 'H',
    notebook: '≡',
    paragraph: '¶',
    callout: '!',
    code: '</>',
    table: '▦',
    list: '≡',
    quote: '“',
    divider: '—',
    image: '▧',
  } as Record<BlockType, string>)[type];
}

function highlightCode(code: string, language: string): string {
  const grammar = Prism.languages[language] || Prism.languages.javascript;
  return Prism.highlight(code || '', grammar, language || 'javascript');
}

function schedulePersistence() {
  if (hydrating || !currentNote.value || conflict.value) return;
  saveState.value = 'dirty';
  if (localSaveTimer !== null) window.clearTimeout(localSaveTimer);
  localSaveTimer = window.setTimeout(() => {
    localSaveTimer = null;
    void saveLocalDraft();
  }, 500);
  if (saveTimer !== null) window.clearTimeout(saveTimer);
  saveTimer = window.setTimeout(() => {
    saveTimer = null;
    void saveCurrent(false);
  }, 1400);
}

async function saveLocalDraft() {
  const note = currentNote.value;
  if (!note || !userId()) return;
  const draft: LocalNoteDraft = {
    baseRevision: note.revision,
    savedAt: Date.now(),
    title: note.title,
    tags: noteTagsText.value.split(/[,，]/).map(value => value.trim()).filter(Boolean),
    folder_id: note.folder_id,
    content: JSON.parse(JSON.stringify(note.content)),
  };
  await putStoredDraft(localDraftKey(note.id), draft);
}

async function saveCurrent(manual = false): Promise<boolean> {
  const note = currentNote.value;
  if (!note || conflict.value || saving.value) return false;
  const fingerprint = noteFingerprint(note);
  if (fingerprint === lastSavedFingerprint && !manual) return true;
  saving.value = true;
  saveState.value = 'saving';
  try {
    const payload = await readPayload(await fetch(`/api/notes/${encodeURIComponent(note.id)}`, {
      method: 'PUT',
      headers: authHeaders(true),
      body: JSON.stringify({
        title: note.title,
        tags: noteTagsText.value.split(/[,，]/).map(value => value.trim()).filter(Boolean),
        content: note.content,
        expected_revision: note.revision,
        folder_id: note.folder_id,
      }),
    }));
    const saved = payload.data as NoteDetail;
    const stillCurrent = (
      currentNote.value?.id === saved.id
      && noteFingerprint(currentNote.value) === fingerprint
    );
    hydrating = true;
    if (stillCurrent) {
      currentNote.value = saved;
      noteTagsText.value = saved.tags.join(', ');
      lastSavedFingerprint = noteFingerprint(saved);
      saveState.value = 'saved';
      await deleteStoredDraft(localDraftKey(saved.id));
    } else if (currentNote.value?.id === saved.id) {
      currentNote.value.revision = saved.revision;
      currentNote.value.updated_at = saved.updated_at;
      lastSavedFingerprint = fingerprint;
      saveState.value = 'dirty';
    }
    const index = notes.value.findIndex(item => item.id === saved.id);
    if (index >= 0) {
      notes.value[index] = {
        ...notes.value[index],
        title: saved.title,
        summary: saved.summary,
        tags: saved.tags,
        revision: saved.revision,
        updated_at: saved.updated_at,
      };
    }
    nextTick(() => {
      hydrating = false;
      if (!stillCurrent) schedulePersistence();
    });
    return true;
  } catch (error) {
    const status = (error as Error & { status?: number }).status;
    if (status === 409) {
      conflict.value = true;
      saveState.value = 'conflict';
    } else {
      saveState.value = 'error';
    }
    if (manual) notesError.value = error instanceof Error ? error.message : '保存失败';
    return false;
  } finally {
    saving.value = false;
  }
}

async function reloadConflict() {
  if (!currentNote.value) return;
  const id = currentNote.value.id;
  currentNote.value = null;
  await selectNote(id);
}

function restoreLocalDraft() {
  const draft = localRecovery.value;
  const note = currentNote.value;
  if (!draft || !note) return;
  note.title = draft.title;
  noteTagsText.value = draft.tags.join(', ');
  note.folder_id = draft.folder_id;
  note.content = draft.content;
  localRecovery.value = null;
  saveState.value = 'dirty';
  schedulePersistence();
}

async function discardLocalDraft() {
  if (!currentNote.value) return;
  await deleteStoredDraft(localDraftKey(currentNote.value.id));
  localRecovery.value = null;
}

async function createNewNote() {
  if (creatingNote.value) return;
  creatingNote.value = true;
  createError.value = '';
  try {
    const payload = await readPayload(await fetch('/api/notes', {
      method: 'POST',
      headers: authHeaders(true),
      body: JSON.stringify({
        title: newNoteTitle.value.trim() || '未命名笔记',
        template_id: selectedTemplateId.value,
        tags: [],
        folder_id: typeof selectedFolder.value === 'number' ? selectedFolder.value : null,
      }),
    }));
    const note = payload.data as NoteDetail;
    newNoteOpen.value = false;
    newNoteTitle.value = '';
    notes.value = [{ ...note }, ...notes.value.filter(item => item.id !== note.id)];
    notesTotal.value += 1;
    await loadFolders();
    applyLoadedNote(note);
  } catch (error) {
    createError.value = error instanceof Error ? error.message : '创建失败';
  } finally {
    creatingNote.value = false;
  }
}

async function removeNote(note: NoteSummary) {
  if (!note || !window.confirm(`删除笔记「${note.title}」？博客中的已有文章不会受影响。`)) return;
  try {
    await readPayload(await fetch(`/api/notes/${encodeURIComponent(note.id)}`, {
      method: 'DELETE',
      headers: authHeaders(),
    }));
    notes.value = notes.value.filter(item => item.id !== note.id);
    notesTotal.value = Math.max(0, notesTotal.value - 1);
    if (currentNote.value?.id === note.id) currentNote.value = null;
    await deleteStoredDraft(localDraftKey(note.id));
    await loadFolders();
  } catch (error) {
    notesError.value = error instanceof Error ? error.message : '删除失败';
  }
}

async function moveCurrentNote(folderValue: string) {
  const note = currentNote.value;
  if (!note) return;
  const folderId = folderValue ? Number(folderValue) : null;
  note.folder_id = folderId;
  const saved = await saveCurrent(true);
  if (saved) await loadFolders();
}

function renderAgentMessage(content: string): string {
  const html = marked.parse(content || '', { breaks: true, gfm: true }) as string;
  return DOMPurify.sanitize(html);
}

function appendNoteAgentMessage(role: 'user' | 'assistant', content = ''): NoteAgentMessage {
  const message = { id: noteAgentMessageId++, role, content };
  noteAgentMessages.value.push(message);
  return message;
}

function handleNoteAgentFeedScroll() {
  const feed = noteAgentFeedRef.value;
  if (!feed) return;
  noteAgentFeedFollowing.value = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 48;
}

function handleNoteAgentFeedWheel(event: WheelEvent) {
  if (event.deltaY < 0) noteAgentFeedFollowing.value = false;
}

function scrollNoteAgentFeed(force = false) {
  nextTick(() => {
    const feed = noteAgentFeedRef.value;
    if (!feed || (!force && !noteAgentFeedFollowing.value)) return;
    feed.scrollTop = feed.scrollHeight;
    noteAgentFeedFollowing.value = true;
  });
}

function noteAgentActivityLabel(eventName: string, raw: string): string {
  try {
    const data = JSON.parse(raw);
    if (eventName === 'tool_call') {
      return `正在查看：${TOOL_NAMES[data.tool] || data.tool || '资料'}`;
    }
    if (eventName === 'thinking') return data.text || '正在分析当前笔记…';
  } catch {
    // Use a generic activity label for plain SSE payloads.
  }
  return '正在分析当前笔记…';
}

async function ensureNoteAgentSession() {
  if (noteAgentSessionId) return noteAgentSessionId;
  const note = currentNote.value;
  if (!note) throw new Error('请先选择笔记');
  const payload = await readPayload(await fetch('/api/psychological-chat/session/start', {
    method: 'POST',
    headers: authHeaders(true),
    body: JSON.stringify({
      sessionTitle: `笔记协作 · ${note.title}`.slice(0, 30),
    }),
  }));
  noteAgentSessionId = String(payload.data.id);
  return noteAgentSessionId;
}

async function sendNoteAgent(text: string) {
  const content = String(text || '').trim();
  const note = currentNote.value;
  if (!content || !note || noteAgentBusy.value) return;
  noteAgentInput.value = '';
  appendNoteAgentMessage('user', content);
  const assistant = appendNoteAgentMessage('assistant', '');
  noteAgentBusy.value = true;
  noteAgentFeedFollowing.value = true;
  noteAgentConfirmation.value = null;
  noteAgentNoteChanged = false;
  noteAgentActivity.value = '正在读取当前笔记…';
  noteAgentAbort?.abort();
  noteAgentAbort = new AbortController();
  let pendingNoteAgentText = '';
  let noteAgentTextFrame: number | null = null;
  const flushNoteAgentText = () => {
    if (noteAgentTextFrame !== null) {
      cancelAnimationFrame(noteAgentTextFrame);
      noteAgentTextFrame = null;
    }
    if (!pendingNoteAgentText) return;
    const target = noteAgentMessages.value.find(message => message.id === assistant.id);
    if (target) target.content = (target.content || '') + pendingNoteAgentText;
    pendingNoteAgentText = '';
    scrollNoteAgentFeed();
  };
  const scheduleNoteAgentTextFlush = (chunk: string) => {
    if (!chunk) return;
    pendingNoteAgentText += chunk;
    if (noteAgentTextFrame === null) {
      noteAgentTextFrame = requestAnimationFrame(() => {
        noteAgentTextFrame = null;
        flushNoteAgentText();
      });
    }
  };
  try {
    const activeSession = await ensureNoteAgentSession();
    let receivedText = false;
    await fetchEventSource('/api/psychological-chat/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        token: getToken() || '',
      },
      body: JSON.stringify({
        sessionId: activeSession,
        userMessage: [
          `[当前笔记协作]`,
          `笔记：${note.title}`,
          `note_id=${note.id}`,
          `revision=${note.revision}`,
          '请先使用 get_note 读取当前笔记；只要 has_more=true，就继续用 next_offset 读取完整内容。',
          '如用户指定本地文件，先检查授权路径；未授权时调用 request_local_file_access 主动申请，批准后再用 list_local_files/read_local_file 读取全文；长文件继续使用 next_offset。',
          '需要导入或重构多块内容时使用 patch_note 的 append_markdown 或 replace_block_markdown，不要把整篇内容塞进一个正文块。',
          '',
          content,
        ].join('\n'),
        agentMode: 'execute',
        resume: false,
      }),
      signal: noteAgentAbort.signal,
      openWhenHidden: true,
      async onopen(response) {
        if (!response.ok) throw new Error(`Agent 连接失败 (${response.status})`);
      },
      onmessage(event) {
        const eventName = event.event || 'message';
        const raw = event.data || '';
        if (eventName === 'confirmation_required') {
          try {
            const data = JSON.parse(raw);
            noteAgentConfirmation.value = {
              confirmationId: data.confirmationId,
              actions: data.actions || [],
            };
            noteAgentActivity.value = '等待你确认笔记修改…';
          } catch {
            noteAgentConfirmation.value = null;
          }
          return;
        }
        if (eventName === 'thinking' || eventName === 'tool_call') {
          noteAgentActivity.value = noteAgentActivityLabel(eventName, raw);
          return;
        }
        if (eventName === 'tool_result') {
          try {
            const data = JSON.parse(raw);
            if (data.tool === 'patch_note' && data.status === 'done') {
              noteAgentNoteChanged = true;
              noteAgentActivity.value = '笔记已修改，正在同步前端…';
            }
          } catch {
            // Keep the generic activity while malformed tool data is ignored.
          }
          return;
        }
        if (eventName === 'message') {
          let chunk = raw;
          try { chunk = JSON.parse(raw).text || ''; } catch { /* plain text */ }
          receivedText = true;
          noteAgentActivity.value = '';
          scheduleNoteAgentTextFlush(chunk);
          return;
        }
        if (eventName === 'error') {
          flushNoteAgentText();
          let message = 'Agent 执行失败';
          try { message = JSON.parse(raw).message || message; } catch { /* ignore */ }
          const target = noteAgentMessages.value.find(item => item.id === assistant.id);
          if (target && !target.content) target.content = message;
          noteAgentBusy.value = false;
          noteAgentConfirmation.value = null;
          noteAgentActivity.value = '';
          return;
        }
        if (eventName === 'done') {
          flushNoteAgentText();
          const target = noteAgentMessages.value.find(item => item.id === assistant.id);
          if (!receivedText && target && !target.content) target.content = '没有找到可用的补充内容。';
          noteAgentBusy.value = false;
          noteAgentActivity.value = '';
          noteAgentConfirmation.value = null;
          if (noteAgentNoteChanged) {
            noteAgentNoteChanged = false;
            void refreshCurrentNoteAfterAgent();
          }
        }
      },
      onclose() {
        flushNoteAgentText();
        noteAgentBusy.value = false;
        noteAgentActivity.value = '';
      },
      onerror(error) {
        throw error;
      },
    });
  } catch (error) {
    flushNoteAgentText();
    if ((error as any)?.name !== 'AbortError') {
      const target = noteAgentMessages.value.find(item => item.id === assistant.id);
      if (target && !target.content) {
        target.content = error instanceof Error ? error.message : 'Agent 请求失败';
      }
    }
    noteAgentBusy.value = false;
    noteAgentActivity.value = '';
  }
}

async function refreshCurrentNoteAfterAgent() {
  const note = currentNote.value;
  if (!note) return;
  try {
    const payload = await readPayload(await fetch(`/api/notes/${encodeURIComponent(note.id)}`, {
      headers: authHeaders(),
      cache: 'no-store',
    }));
    const refreshed = payload.data as NoteDetail;
    hydrating = true;
    currentNote.value = refreshed;
    noteTagsText.value = refreshed.tags.join(', ');
    lastSavedFingerprint = noteFingerprint(refreshed);
    saveState.value = 'saved';
    const index = notes.value.findIndex(item => item.id === refreshed.id);
    if (index >= 0) notes.value[index] = { ...notes.value[index], ...refreshed };
    nextTick(() => {
      hydrating = false;
      resizeNotebookEditors();
    });
  } catch (error) {
    notesError.value = error instanceof Error ? error.message : '笔记同步失败';
  }
}

async function resolveNoteAgentConfirmation(
  decision: 'approve' | 'reject',
  scope: 'task' | 'always' | null = null,
) {
  const confirmation = noteAgentConfirmation.value;
  if (!confirmation || !noteAgentSessionId || noteAgentConfirming.value) return;
  const grantingLocalAccess = Boolean(
    confirmation.actions.some(action => action.tool === 'request_local_file_access'),
  );
  noteAgentConfirming.value = true;
  try {
    await readPayload(await fetch(
      `/api/psychological-chat/session/${encodeURIComponent(noteAgentSessionId)}/confirmation`,
      {
        method: 'POST',
        headers: authHeaders(true),
        body: JSON.stringify({
          confirmationId: confirmation.confirmationId,
          decision,
          ...(scope ? { scope } : {}),
        }),
      },
    ));
    noteAgentConfirmation.value = null;
    noteAgentActivity.value = decision === 'approve'
      ? (grantingLocalAccess ? '已允许本地文件访问，正在继续读取…' : '已允许，正在修改笔记…')
      : (grantingLocalAccess ? '已拒绝本地文件访问' : '已拒绝修改');
    if (scope === 'always') {
      window.dispatchEvent(new CustomEvent('workbench:local-grants-changed'));
    }
  } catch (error) {
    noteAgentActivity.value = error instanceof Error ? error.message : '确认失败';
  } finally {
    noteAgentConfirming.value = false;
  }
}

function closeNoteAgent() {
  noteAgentAbort?.abort();
  noteAgentAbort = null;
  noteAgentOpen.value = false;
  noteAgentBusy.value = false;
  noteAgentActivity.value = '';
  noteAgentConfirmation.value = null;
}

function handleDocumentMouseDown(event: MouseEvent) {
  if (!slashMenu.value.open) return;
  const target = event.target;
  if (target instanceof Element && target.closest('.note-slash-menu')) return;
  slashMenu.value.open = false;
}

watch(currentNote, () => schedulePersistence(), { deep: true });
watch(noteTagsText, () => schedulePersistence());
watch(noteSearch, () => {
  if (searchTimer !== null) window.clearTimeout(searchTimer);
  searchTimer = window.setTimeout(() => {
    searchTimer = null;
    void loadNotes(true);
  }, 350);
});

onMounted(async () => {
  document.addEventListener('mousedown', handleDocumentMouseDown);
  await Promise.all([loadTemplates(), loadFolders()]);
  await loadNotes(true);
});

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', handleDocumentMouseDown);
  noteAgentAbort?.abort();
  if (searchTimer !== null) window.clearTimeout(searchTimer);
  if (saveTimer !== null) window.clearTimeout(saveTimer);
  if (localSaveTimer !== null) {
    window.clearTimeout(localSaveTimer);
    void saveLocalDraft();
  }
  if (currentNote.value && noteFingerprint(currentNote.value) !== lastSavedFingerprint) {
    void saveCurrent(false);
  }
});
</script>

<style scoped>
.notes-workspace {
  --note-ink: #202538;
  --note-muted: #7c8497;
  --note-line: rgba(94, 104, 137, 0.14);
  --note-paper: rgba(255, 255, 255, 0.84);
  display: grid;
  gap: 14px;
  color: var(--note-ink);
}

.eyebrow {
  color: #768097;
  font-size: calc(var(--wb-font-scale) * 8px);
  font-weight: 760;
  letter-spacing: 0.16em;
}

.notes-heading {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
}

.notes-heading h1 {
  margin: 4px 0 5px;
  font-family: 'Noto Sans SC', sans-serif;
  font-size: calc(var(--wb-font-scale) * 28px);
  letter-spacing: -0.04em;
}

.notes-heading p {
  max-width: 620px;
  margin: 0;
  color: var(--note-muted);
  font-size: calc(var(--wb-font-scale) * 9px);
  line-height: 1.65;
}

.notes-heading-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.notes-count {
  color: #8f96a7;
  font-size: calc(var(--wb-font-scale) * 8px);
  white-space: nowrap;
}

.notes-primary {
  display: inline-flex;
  height: 36px;
  align-items: center;
  gap: 7px;
  padding: 0 14px;
  border: 0;
  border-radius: 9px;
  background: #202536;
  color: white;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 9px);
  font-weight: 650;
  cursor: pointer;
}

.notes-primary svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
}

.notes-layout {
  display: grid;
  grid-template-columns: minmax(250px, 300px) minmax(0, 1fr);
  min-height: calc(100vh - 235px);
  overflow: hidden;
  border: 1px solid var(--note-line);
  border-radius: 16px;
  background:
    linear-gradient(90deg, rgba(246, 247, 251, 0.92), rgba(252, 252, 253, 0.82));
  box-shadow: 0 18px 42px rgba(38, 48, 74, 0.07);
}

.notes-index {
  display: grid;
  align-content: start;
  gap: 10px;
  padding: 16px;
  border-right: 1px solid var(--note-line);
  background:
    radial-gradient(circle at 0 0, rgba(91, 123, 255, 0.08), transparent 34%),
    rgba(247, 248, 252, 0.76);
}

.notes-search {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 34px;
  padding: 0 10px;
  border: 1px solid rgba(94, 104, 137, 0.14);
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.8);
}

.notes-search svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: #9299aa;
  stroke-width: 1.8;
}

.notes-search input,
.note-tags-input input,
.note-title-input,
.note-section-head input,
.note-heading-editor input,
.note-heading-editor select,
.note-paragraph,
.note-callout input,
.note-callout textarea,
.note-callout select,
.note-code input,
.note-code select,
.note-code textarea,
.note-table-editor input,
.note-list-item input[type="text"],
.note-quote input,
.note-quote textarea,
.note-image-block input,
.note-new-title input {
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: inherit;
  font: inherit;
}

.notes-search input {
  width: 100%;
  font-size: calc(var(--wb-font-scale) * 8.5px);
}

.notes-index-meta {
  display: flex;
  justify-content: space-between;
  padding: 2px 3px;
  color: #8b93a5;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  letter-spacing: 0.06em;
}

.note-folders {
  display: grid;
  gap: 3px;
  padding: 7px 0 8px;
  border-top: 1px solid rgba(94, 104, 137, 0.09);
  border-bottom: 1px solid rgba(94, 104, 137, 0.09);
}

.note-folders > button,
.note-folder-row {
  display: flex;
  height: 31px;
  align-items: center;
  gap: 7px;
  width: 100%;
  padding: 0 7px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: #737c90;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-folders > button {
  cursor: pointer;
}

.note-folders > button:hover,
.note-folder-row:hover {
  background: rgba(255, 255, 255, 0.6);
}

.note-folders > button.active,
.note-folder-row.active {
  border-color: rgba(91, 123, 255, 0.14);
  background: rgba(91, 123, 255, 0.06);
  color: #5268c5;
}

.note-folders strong {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  font-weight: 580;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.note-folders small {
  color: #a0a7b6;
  font-size: calc(var(--wb-font-scale) * 7px);
}

.folder-glyph {
  width: 15px;
  color: #8f98ab;
  font-size: 9px;
  text-align: center;
}

.note-folder-open {
  display: flex;
  min-width: 0;
  flex: 1;
  height: 100%;
  align-items: center;
  gap: 7px;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}

.note-folder-action {
  width: 18px;
  height: 20px;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: #a1a7b5;
  font-size: 9px;
  opacity: 0;
  cursor: pointer;
}

.note-folder-row:hover .note-folder-action {
  opacity: 1;
}

.note-folder-action.danger:hover {
  color: #bd5e63;
}

.note-folder-create {
  display: grid;
  grid-template-columns: 1fr auto auto;
  gap: 4px;
  padding: 4px 6px;
}

.note-folder-create input {
  height: 27px;
  min-width: 0;
  padding: 0 7px;
  border: 1px solid rgba(91, 123, 255, 0.2);
  border-radius: 6px;
  outline: 0;
  background: white;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-folder-create button {
  border: 0;
  background: transparent;
  color: #5b70c9;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  cursor: pointer;
}

.note-folder-add {
  width: max-content !important;
  color: #7182bd !important;
}

.notes-list {
  display: grid;
  align-content: start;
  gap: 5px;
}

.note-list-card {
  position: relative;
  display: grid;
  grid-template-columns: 3px minmax(0, 1fr) 20px;
  gap: 7px;
  width: 100%;
  padding: 10px 9px;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  color: inherit;
}

.note-list-card:hover {
  background: rgba(255, 255, 255, 0.66);
}

.note-list-card.active {
  border-color: rgba(91, 123, 255, 0.16);
  background: rgba(255, 255, 255, 0.9);
  box-shadow: 0 7px 18px rgba(48, 61, 102, 0.06);
}

.note-list-accent {
  width: 3px;
  flex: 0 0 3px;
  border-radius: 99px;
  background: #6a7eef;
}

.note-list-open {
  display: flex;
  min-width: 0;
  align-items: stretch;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.note-list-delete {
  width: 20px;
  height: 22px;
  align-self: start;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: #b3b8c5;
  font-size: 12px;
  opacity: 0;
  cursor: pointer;
}

.note-list-card:hover .note-list-delete,
.note-list-card.active .note-list-delete {
  opacity: 1;
}

.note-list-delete:hover {
  background: rgba(190, 88, 94, 0.08);
  color: #b55257;
}

.note-list-accent.accent-teal { background: #28a58d; }
.note-list-accent.accent-amber { background: #d4922e; }
.note-list-accent.accent-rose { background: #cc6678; }
.note-list-accent.accent-blue { background: #4c91d8; }

.note-template-grid > button.accent-teal { --template-accent: #28a58d; }
.note-template-grid > button.accent-amber { --template-accent: #d4922e; }
.note-template-grid > button.accent-rose { --template-accent: #cc6678; }
.note-template-grid > button.accent-blue { --template-accent: #4c91d8; }

.note-list-copy {
  display: grid;
  min-width: 0;
  flex: 1;
  gap: 4px;
}

.note-list-copy strong,
.note-list-copy small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.note-list-copy strong {
  color: #343a4e;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.note-list-copy small {
  color: #8c94a6;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.note-list-copy > span {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  color: #a0a6b4;
  font-size: calc(var(--wb-font-scale) * 7px);
}

.note-list-copy i {
  font-style: normal;
}

.notes-empty {
  display: grid;
  min-height: 120px;
  place-content: center;
  gap: 5px;
  padding: 14px;
  text-align: center;
}

.notes-empty strong {
  color: #626a7e;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.notes-empty small,
.notes-empty button {
  color: #939aac;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.notes-empty button {
  border: 0;
  background: transparent;
  cursor: pointer;
}

.notes-load-more {
  height: 30px;
  border: 1px solid var(--note-line);
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.62);
  color: #7a8295;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8px);
  cursor: pointer;
}

.note-editor {
  min-width: 0;
  background:
    linear-gradient(rgba(255, 255, 255, 0.86), rgba(255, 255, 255, 0.86)),
    radial-gradient(circle at 85% 0, rgba(62, 178, 153, 0.08), transparent 32%);
}

.note-editor-head {
  position: sticky;
  top: 0;
  z-index: 8;
  display: grid;
  gap: 9px;
  padding: 20px 26px 13px;
  border-bottom: 1px solid var(--note-line);
  background: rgba(255, 255, 255, 0.9);
  backdrop-filter: blur(16px);
}

.note-title-input {
  width: 100%;
  font-size: calc(var(--wb-font-scale) * 22px);
  font-weight: 720;
  letter-spacing: -0.03em;
}

.note-meta-row {
  display: flex;
  align-items: center;
  gap: 9px;
}

.note-template-badge {
  padding: 4px 8px;
  border-radius: 999px;
  background: rgba(91, 123, 255, 0.08);
  color: #596fc7;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.note-folder-select {
  display: flex;
  align-items: center;
  gap: 5px;
  color: #9aa1b1;
  font-size: calc(var(--wb-font-scale) * 8px);
  white-space: nowrap;
}

.note-folder-select select {
  max-width: 120px;
  height: 26px;
  padding: 0 21px 0 7px;
  border: 1px solid rgba(94, 104, 137, 0.13);
  border-radius: 7px;
  outline: 0;
  background: rgba(248, 249, 252, 0.9);
  color: #687187;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.note-tags-input {
  display: flex;
  min-width: 0;
  flex: 1;
  align-items: center;
  gap: 6px;
  color: #9aa1b1;
  font-size: calc(var(--wb-font-scale) * 8px);
  white-space: nowrap;
}

.note-tags-input input {
  width: 100%;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-save-state {
  color: #939aac;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  white-space: nowrap;
}

.note-save-state.is-error,
.note-save-state.is-conflict { color: #b45458; }
.note-save-state.is-saved { color: #238161; }

.note-save-button {
  height: 29px;
  padding: 0 10px;
  border: 1px solid rgba(91, 123, 255, 0.18);
  border-radius: 8px;
  background: rgba(91, 123, 255, 0.06);
  color: #566dcc;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8px);
  cursor: pointer;
}

.note-agent-trigger {
  display: inline-flex;
  height: 29px;
  align-items: center;
  gap: 5px;
  padding: 0 9px;
  border: 1px solid rgba(72, 163, 141, 0.18);
  border-radius: 8px;
  background: rgba(45, 166, 136, 0.07);
  color: #25866d;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8px);
  cursor: pointer;
}

.note-agent-trigger span { font-size: 10px; }

.note-recovery,
.note-conflict {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 14px 26px 0;
  padding: 10px 12px;
  border: 1px solid rgba(91, 123, 255, 0.18);
  border-radius: 10px;
  background: rgba(239, 243, 255, 0.92);
  color: #5c6680;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-recovery > span {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border-radius: 8px;
  background: #5b7bff;
  color: white;
}

.note-recovery > div {
  display: grid;
  flex: 1;
  gap: 2px;
}

.note-recovery small { color: #8a93a8; }
.note-recovery button,
.note-conflict button {
  border: 0;
  background: transparent;
  color: #5068ca;
  font: inherit;
  cursor: pointer;
}

.note-conflict {
  border-color: rgba(201, 102, 88, 0.22);
  background: rgba(255, 244, 241, 0.9);
  color: #8e504b;
}

.note-conflict span { flex: 1; }

.note-section-tabs {
  position: sticky;
  top: 91px;
  z-index: 6;
  display: flex;
  gap: 5px;
  overflow-x: auto;
  padding: 9px 26px;
  border-bottom: 1px solid var(--note-line);
  background: rgba(252, 252, 254, 0.92);
}

.note-section-tabs button {
  height: 27px;
  flex: 0 0 auto;
  padding: 0 9px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: #8c93a5;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  cursor: pointer;
}

.note-section-tabs button.active {
  border-color: rgba(91, 123, 255, 0.16);
  background: white;
  color: #5368c3;
}

.note-add-section {
  color: #5d73cf !important;
}

.note-format-toolbar {
  position: sticky;
  top: 136px;
  z-index: 7;
  display: flex;
  width: fit-content;
  max-width: calc(100% - 52px);
  align-items: center;
  gap: 5px;
  overflow-x: auto;
  margin: 7px 26px 0 auto;
  padding: 4px 5px;
  border: 1px solid rgba(94, 104, 137, 0.13);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 7px 20px rgba(34, 43, 70, 0.08);
  backdrop-filter: blur(16px);
  scrollbar-width: none;
}

.note-format-toolbar::-webkit-scrollbar {
  display: none;
}

.note-format-toolbar.inactive {
  color: #a0a7b6;
}

.note-format-context {
  padding: 0 6px 0 3px;
  color: #8991a3;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  white-space: nowrap;
}

.note-format-buttons {
  display: flex;
  gap: 2px;
  padding-right: 4px;
  border-right: 1px solid rgba(94, 104, 137, 0.1);
}

.note-format-buttons button {
  display: grid;
  width: 25px;
  height: 25px;
  padding: 0;
  place-items: center;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: #596176;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  cursor: pointer;
}

.note-format-buttons button:hover:not(:disabled),
.note-format-buttons button.active {
  border-color: rgba(91, 123, 255, 0.14);
  background: rgba(91, 123, 255, 0.08);
  color: #4f67ca;
}

.note-format-buttons.align button {
  font-size: calc(var(--wb-font-scale) * 9px);
}

.note-format-size {
  display: flex;
  height: 25px;
  align-items: center;
  gap: 3px;
  padding: 0 5px;
  border-right: 1px solid rgba(94, 104, 137, 0.1);
  color: #8b93a5;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.note-format-size select {
  height: 24px;
  padding: 0 16px 0 2px;
  border: 0;
  outline: 0;
  background: transparent;
  color: #596176;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.note-format-colors {
  display: flex;
  gap: 3px;
  padding: 0 6px;
  border-right: 1px solid rgba(94, 104, 137, 0.1);
}

.note-format-colors button {
  width: 15px;
  height: 15px;
  padding: 0;
  border: 2px solid transparent;
  border-radius: 50%;
  outline: 1px solid rgba(64, 73, 98, 0.1);
  background: var(--format-color);
  cursor: pointer;
}

.note-format-colors button.active {
  border-color: white;
  outline: 2px solid var(--format-color);
}

.note-format-toolbar button:disabled,
.note-format-toolbar select:disabled {
  opacity: 0.35;
  cursor: default;
}

.note-format-clear {
  height: 25px;
  padding: 0 7px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #7f8799;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  cursor: pointer;
}

.note-format-clear:hover:not(:disabled) {
  background: rgba(94, 104, 137, 0.07);
  color: #596176;
}

.note-sections {
  display: grid;
  gap: 18px;
  padding: 20px 26px 30px;
}

.note-section {
  scroll-margin-top: 145px;
}

.note-section-head {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 6px;
}

.note-section-head > span {
  color: #a0a7b7;
  font-size: calc(var(--wb-font-scale) * 7px);
  font-weight: 700;
  letter-spacing: 0.08em;
}

.note-section-head input {
  flex: 1;
  color: #596176;
  font-size: calc(var(--wb-font-scale) * 10px);
  font-weight: 700;
}

.note-section-head button {
  border: 0;
  background: transparent;
  color: #b0b5c2;
  cursor: pointer;
}

.note-block {
  position: relative;
  display: grid;
  grid-template-columns: 38px minmax(0, 1fr);
  gap: 3px;
  padding: 3px 0;
  border-radius: 9px;
}

.note-block:hover {
  background: rgba(245, 247, 252, 0.64);
}

.note-block.selected {
  outline: 1px solid rgba(91, 123, 255, 0.3);
  outline-offset: 1px;
  background: rgba(91, 123, 255, 0.035);
}

.note-block.block-notebook,
.note-block.block-paragraph {
  display: block;
  padding: 0;
  background: transparent;
}

.note-block.block-notebook .note-block-gutter,
.note-block.block-paragraph .note-block-gutter {
  display: none;
}

.note-block.block-notebook:hover,
.note-block.block-paragraph:hover {
  background: transparent;
}

.note-block-gutter {
  display: grid;
  grid-template-columns: repeat(2, 18px);
  align-items: center;
  gap: 2px;
  align-content: start;
  padding-top: 2px;
  opacity: 0;
  transition: opacity 120ms ease;
}

.note-block:hover .note-block-gutter,
.note-block:focus-within .note-block-gutter {
  opacity: 1;
}

.note-block-gutter button {
  width: 18px;
  height: 18px;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: #9aa1b1;
  font-size: 9px;
  cursor: pointer;
}

.note-block-gutter .block-select-handle {
  width: 18px;
  height: 18px;
  border-radius: 6px;
  color: #7d879b;
  font-size: 8px;
  font-weight: 750;
}

.note-block.selected .block-select-handle {
  background: rgba(91, 123, 255, 0.12);
  color: #536bcf;
}

.note-block-gutter button:hover:not(:disabled) {
  background: white;
  color: #596176;
}

.note-block-gutter button:disabled { opacity: 0.25; }

.note-block-body { min-width: 0; }

.note-heading-editor {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 2px 4px;
}

.note-heading-editor select {
  width: 38px;
  color: #8e96a8;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-heading-editor input {
  flex: 1;
  min-height: 25px;
  padding: 1px 2px;
  font-weight: 620;
  line-height: 1.35;
}

.note-heading-editor input.level-1 { font-size: calc(var(--wb-font-scale) * 20px); }
.note-heading-editor input.level-2 { font-size: calc(var(--wb-font-scale) * 16px); }
.note-heading-editor input.level-3 { font-size: calc(var(--wb-font-scale) * 14px); }
.note-heading-editor input.level-4,
.note-heading-editor input.level-5,
.note-heading-editor input.level-6 { font-size: calc(var(--wb-font-scale) * 11.5px); }

.note-paragraph {
  display: block;
  width: 100%;
  min-height: 29px;
  max-height: 1600px;
  box-sizing: border-box;
  overflow: hidden;
  resize: none;
  padding: 3px 2px 7px;
  border: 0;
  outline: 0;
  background: transparent;
  color: #343b4e;
  font-size: calc(var(--wb-font-scale) * 11px);
  line-height: 1.78;
  white-space: pre-wrap;
  field-sizing: content;
}

.note-notebook {
  display: block;
  width: 100%;
  min-height: 29px;
  max-height: 1600px;
  box-sizing: border-box;
  overflow: hidden;
  resize: none;
  padding: 3px 2px 7px;
  border: 0;
  outline: 0;
  background: transparent;
  color: #343b4e;
  font-size: calc(var(--wb-font-scale) * 11px);
  line-height: 1.78;
  white-space: pre-wrap;
  field-sizing: content;
}

.note-notebook::placeholder {
  color: #b5bac6;
}

.note-callout {
  margin: 2px 3px;
  padding: 8px 10px;
  border-left: 3px solid #6380f5;
  border-radius: 3px 10px 10px 3px;
  background: rgba(91, 123, 255, 0.065);
}

.note-callout.variant-warning { border-color: #d69331; background: rgba(214, 147, 49, 0.08); }
.note-callout.variant-success { border-color: #2e9d74; background: rgba(46, 157, 116, 0.075); }
.note-callout.variant-danger { border-color: #c95c61; background: rgba(201, 92, 97, 0.075); }

.note-callout-head {
  display: flex;
  align-items: center;
  gap: 7px;
}

.note-callout-head select {
  width: 56px;
  color: #687187;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.note-callout-head input {
  flex: 1;
  font-size: calc(var(--wb-font-scale) * 9px);
  font-weight: 700;
}

.note-callout textarea {
  width: 100%;
  min-height: 26px;
  max-height: 800px;
  box-sizing: border-box;
  overflow: hidden;
  resize: none;
  margin-top: 6px;
  font-size: calc(var(--wb-font-scale) * 9px);
  line-height: 1.65;
  field-sizing: content;
}

.note-code {
  overflow: hidden;
  margin: 4px 3px;
  border: 1px solid rgba(48, 61, 92, 0.14);
  border-radius: 11px;
  background: #121927;
  color: #dce6f5;
}

.note-code-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 11px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.note-code-head input,
.note-code-head select {
  color: #c7d3e6;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-code-head select { color-scheme: dark; }

.note-code-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  min-height: 72px;
  align-items: stretch;
}

.note-code-grid textarea,
.note-code-grid pre {
  min-height: 72px;
  max-height: 520px;
  box-sizing: border-box;
  margin: 0;
  padding: 12px;
  overflow: auto;
  border: 0;
  background: transparent;
  color: #dce6f5;
  font: 11px/1.65 'Cascadia Code', 'Consolas', monospace;
  white-space: pre;
}

.note-code-grid textarea {
  overflow: hidden;
  resize: none;
  border-right: 1px solid rgba(255, 255, 255, 0.07);
  outline: 0;
  field-sizing: content;
}

.note-code .token.comment { color: #6f8299; }
.note-code .token.keyword { color: #a9a2ff; }
.note-code .token.string { color: #8bd6b1; }
.note-code .token.number { color: #f0bb78; }
.note-code .token.function { color: #80bfff; }
.note-code .token.operator,
.note-code .token.punctuation { color: #9caac0; }

.note-table-actions {
  display: flex;
  justify-content: flex-end;
  gap: 5px;
  margin-bottom: 5px;
}

.note-table-actions button,
.note-inline-add {
  border: 0;
  background: transparent;
  color: #6177d3;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  cursor: pointer;
}

.note-table-scroll {
  overflow-x: auto;
  border: 1px solid var(--note-line);
  border-radius: 9px;
}

.note-table-editor table {
  width: 100%;
  border-collapse: collapse;
}

.note-table-editor th,
.note-table-editor td {
  min-width: 120px;
  padding: 0;
  border: 1px solid rgba(94, 104, 137, 0.12);
  background: rgba(255, 255, 255, 0.74);
}

.note-table-editor th {
  position: relative;
  background: rgba(241, 244, 250, 0.9);
}

.note-table-editor input {
  width: 100%;
  padding: 8px 9px;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-table-editor th > button {
  position: absolute;
  top: 2px;
  right: 2px;
  border: 0;
  background: transparent;
  color: #aeb4c2;
  cursor: pointer;
}

.note-table-editor .row-action {
  min-width: 28px;
  width: 28px;
  background: transparent;
}

.note-table-editor .row-action button {
  border: 0;
  background: transparent;
  color: #aeb4c2;
  cursor: pointer;
}

.note-list-style {
  display: flex;
  gap: 4px;
  margin-bottom: 5px;
}

.note-list-style button {
  padding: 3px 7px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: #9299a9;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7px);
  cursor: pointer;
}

.note-list-style button.active {
  border-color: rgba(91, 123, 255, 0.16);
  background: rgba(91, 123, 255, 0.06);
  color: #586fcf;
}

.note-list-item {
  width: 100%;
  box-sizing: border-box;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 3px 8px;
}

.note-list-block {
  width: 100%;
  min-width: 0;
}

.note-list-item > span {
  width: 18px;
  color: #939bac;
  font-size: calc(var(--wb-font-scale) * 8px);
  text-align: right;
}

.note-list-item input[type="text"] {
  width: 100%;
  min-width: 0;
  flex: 1 1 auto;
  padding: 4px 0;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.note-list-item button {
  border: 0;
  background: transparent;
  color: #b0b5c1;
  cursor: pointer;
}

.note-quote {
  margin: 2px 3px;
  padding: 7px 10px;
  border-left: 3px solid #9da6bb;
  background: rgba(244, 246, 250, 0.72);
}

.note-quote textarea,
.note-quote input {
  width: 100%;
  font-size: calc(var(--wb-font-scale) * 9px);
  line-height: 1.6;
}

.note-quote textarea {
  min-height: 25px;
  max-height: 800px;
  box-sizing: border-box;
  overflow: hidden;
  resize: none;
  field-sizing: content;
}

.note-quote input {
  margin-top: 4px;
  color: #9299a9;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-image-block {
  display: grid;
  gap: 6px;
}

.note-image-block input {
  padding: 7px 8px;
  border: 1px solid var(--note-line);
  border-radius: 7px;
  background: rgba(255, 255, 255, 0.72);
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-image-block img {
  max-width: 100%;
  max-height: 360px;
  border-radius: 10px;
  object-fit: contain;
}

.note-divider {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 13px 4px;
}

.note-divider::before,
.note-divider::after {
  height: 1px;
  flex: 1;
  background: var(--note-line);
  content: '';
}

.note-divider span {
  color: #b0b5c2;
  font-size: 6px;
  letter-spacing: 0.12em;
}

.note-editor-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 26px 18px;
  border-top: 1px solid var(--note-line);
}

.note-editor-foot > div {
  display: flex;
  gap: 9px;
}

.note-foot-hint {
  color: #9ba2b1 !important;
  text-align: right;
}

.note-editor-foot span {
  color: #9aa1b1;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.note-editor-foot button {
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8px);
  cursor: pointer;
}

.note-editor-empty {
  display: grid;
  min-height: 520px;
  place-content: center;
  justify-items: center;
  gap: 8px;
  text-align: center;
}

.note-empty-mark {
  display: grid;
  width: 52px;
  height: 52px;
  place-items: center;
  border-radius: 16px;
  background: linear-gradient(145deg, #eaf0ff, #dce5ff);
  color: #536cd1;
  font-size: 18px;
  font-weight: 800;
}

.note-editor-empty strong {
  color: #5a6276;
  font-size: calc(var(--wb-font-scale) * 11px);
}

.note-editor-empty p {
  max-width: 390px;
  margin: 0;
  color: #939aaa;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  line-height: 1.65;
}

.note-editor-empty button {
  margin-top: 4px;
  padding: 7px 12px;
  border: 1px solid rgba(91, 123, 255, 0.18);
  border-radius: 8px;
  background: rgba(91, 123, 255, 0.06);
  color: #566dcc;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8px);
  cursor: pointer;
}

.note-modal {
  position: fixed;
  inset: 0;
  z-index: 90;
  display: grid;
  place-items: center;
  padding: 20px;
  background: rgba(18, 23, 39, 0.34);
  backdrop-filter: blur(8px);
}

.note-template-panel {
  width: min(720px, 96vw);
  max-height: 88vh;
  overflow: auto;
  padding: 20px;
  border: 1px solid rgba(94, 104, 137, 0.16);
  border-radius: 16px;
  background: #fbfcfe;
  box-shadow: 0 26px 80px rgba(20, 29, 56, 0.2);
}

.note-template-panel > header {
  display: flex;
  justify-content: space-between;
}

.note-template-panel h2 {
  margin: 4px 0;
  font-size: calc(var(--wb-font-scale) * 20px);
}

.note-template-panel p {
  margin: 0;
  color: #858d9f;
  font-size: calc(var(--wb-font-scale) * 8.5px);
}

.note-template-panel > header button {
  align-self: flex-start;
  border: 0;
  background: transparent;
  color: #9ba2b1;
  font-size: 20px;
  cursor: pointer;
}

.note-template-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px;
  margin: 18px 0 14px;
}

.note-template-grid > button {
  position: relative;
  display: grid;
  gap: 6px;
  min-height: 126px;
  padding: 12px;
  overflow: hidden;
  border: 1px solid var(--note-line);
  border-radius: 11px;
  background: white;
  color: inherit;
  text-align: left;
  cursor: pointer;
}

.note-template-grid > button::before {
  width: 18px;
  height: 3px;
  border-radius: 99px;
  background: var(--template-accent, #6a7eef);
  content: '';
}

.note-template-grid > button.selected {
  border-color: rgba(91, 123, 255, 0.4);
  box-shadow: 0 10px 24px rgba(69, 86, 150, 0.09);
}

.note-template-grid > button > span {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border-radius: 8px;
  background: rgba(91, 123, 255, 0.08);
  font-size: 10px;
  font-weight: 800;
}

.note-template-grid strong {
  font-size: calc(var(--wb-font-scale) * 9px);
}

.note-template-grid small {
  color: #858d9f;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  line-height: 1.55;
}

.note-template-grid i {
  color: #a0a7b6;
  font-size: calc(var(--wb-font-scale) * 7px);
  font-style: normal;
}

.note-new-title {
  display: grid;
  gap: 5px;
  color: #858d9f;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-new-title input {
  height: 36px;
  padding: 0 10px;
  border: 1px solid var(--note-line);
  border-radius: 8px;
  background: white;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.note-template-panel > footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 14px;
}

.note-template-panel > footer span {
  color: #b45353;
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-template-panel > footer button {
  height: 34px;
  padding: 0 14px;
  border: 0;
  border-radius: 8px;
  background: #202536;
  color: white;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  cursor: pointer;
}

.note-modal-enter-active,
.note-modal-leave-active {
  transition: opacity 160ms ease;
}

.note-modal-enter-from,
.note-modal-leave-to {
  opacity: 0;
}

.note-agent-popover {
  position: fixed;
  right: 26px;
  bottom: 26px;
  z-index: 95;
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr) auto;
  width: min(390px, calc(100vw - 40px));
  height: min(560px, calc(100vh - 90px));
  overflow: hidden;
  border: 1px solid rgba(78, 91, 127, 0.16);
  border-radius: 16px;
  background: rgba(252, 253, 255, 0.96);
  box-shadow: 0 24px 70px rgba(22, 31, 58, 0.23);
  backdrop-filter: blur(22px);
}

.note-agent-popover > header {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 13px 14px;
  border-bottom: 1px solid var(--note-line);
}

.note-agent-orbit {
  display: grid;
  width: 30px;
  height: 30px;
  place-items: center;
  border-radius: 9px;
  background: linear-gradient(145deg, #dff7f0, #c9eee3);
  color: #238066;
  font-size: 12px;
}

.note-agent-popover > header > span:nth-child(2) {
  display: grid;
  flex: 1;
  gap: 2px;
}

.note-agent-popover header strong {
  font-size: calc(var(--wb-font-scale) * 9px);
}

.note-agent-popover header small {
  overflow: hidden;
  color: #969dad;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.note-agent-popover header button {
  border: 0;
  background: transparent;
  color: #9da4b2;
  font-size: 18px;
  cursor: pointer;
}

.note-agent-quick {
  display: flex;
  gap: 5px;
  padding: 8px 12px;
  border-bottom: 1px solid var(--note-line);
}

.note-agent-quick button {
  height: 25px;
  flex: 1;
  border: 1px solid rgba(74, 158, 137, 0.14);
  border-radius: 7px;
  background: rgba(45, 166, 136, 0.05);
  color: #4e786d;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7px);
  cursor: pointer;
}

.note-agent-feed {
  display: grid;
  align-content: start;
  gap: 9px;
  overflow-y: auto;
  overflow-anchor: none;
  padding: 12px;
}

.note-agent-feed.is-streaming article {
  transition: none;
}

.note-agent-empty {
  display: grid;
  place-content: center;
  justify-items: center;
  gap: 6px;
  min-height: 220px;
  text-align: center;
}

.note-agent-empty strong {
  color: #626b7f;
  font-size: calc(var(--wb-font-scale) * 9px);
}

.note-agent-empty small {
  max-width: 260px;
  color: #969dac;
  font-size: calc(var(--wb-font-scale) * 8px);
  line-height: 1.6;
}

.note-agent-feed article {
  display: grid;
  gap: 4px;
  max-width: 92%;
}

.note-agent-feed article > span {
  color: #9ba2b1;
  font-size: calc(var(--wb-font-scale) * 6.5px);
}

.note-agent-feed article > div {
  padding: 8px 10px;
  border-radius: 9px;
  color: #4d566a;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  line-height: 1.65;
}

.note-agent-feed article > div p {
  margin: 0 0 6px;
}

.note-agent-feed article > div p:last-child {
  margin-bottom: 0;
}

.note-agent-feed .role-user {
  justify-self: end;
}

.note-agent-feed .role-user > div {
  background: #202536;
  color: white;
}

.note-agent-feed .role-user > span {
  text-align: right;
}

.note-agent-feed .role-assistant > div {
  background: rgba(239, 243, 249, 0.9);
}

.note-agent-activity {
  display: flex;
  align-items: center;
  gap: 7px;
  color: #728096;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.note-agent-activity i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #29a580;
  box-shadow: 0 0 0 4px rgba(41, 165, 128, 0.09);
  animation: note-agent-pulse 1.1s ease-in-out infinite;
}

@keyframes note-agent-pulse {
  50% { opacity: 0.4; transform: scale(0.85); }
}

.note-agent-compose {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 7px;
  padding: 10px 12px 12px;
  border-top: 1px solid var(--note-line);
}

.note-agent-confirmation {
  display: grid;
  gap: 6px;
  margin: 0 12px 8px;
  padding: 9px 10px;
  border: 1px solid rgba(211, 145, 43, 0.2);
  border-radius: 9px;
  background: rgba(255, 247, 227, 0.92);
  color: #755a2f;
}

.note-agent-confirmation strong {
  font-size: calc(var(--wb-font-scale) * 8px);
}

.note-agent-confirmation > span {
  color: #9b7b43;
  font-size: calc(var(--wb-font-scale) * 7.5px);
}

.note-agent-confirmation > div {
  display: flex;
  gap: 5px;
}

.note-agent-confirmation button {
  height: 25px;
  padding: 0 9px;
  border: 1px solid rgba(150, 104, 32, 0.18);
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.7);
  color: #725527;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  cursor: pointer;
}

.note-agent-confirmation button:first-child {
  background: #9a6b20;
  color: white;
}

.note-agent-compose textarea {
  resize: none;
  min-height: 44px;
  padding: 8px 9px;
  border: 1px solid rgba(94, 104, 137, 0.14);
  border-radius: 9px;
  outline: 0;
  background: white;
  color: #4e566b;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  line-height: 1.5;
}

.note-agent-compose button {
  width: 48px;
  border: 0;
  border-radius: 9px;
  background: #202536;
  color: white;
  font: inherit;
  font-size: calc(var(--wb-font-scale) * 7.5px);
  cursor: pointer;
}

.note-agent-compose button:disabled {
  opacity: 0.45;
  cursor: default;
}

.note-agent-pop-enter-active,
.note-agent-pop-leave-active {
  transition: opacity 150ms ease, transform 150ms ease;
}

.note-agent-pop-enter-from,
.note-agent-pop-leave-to {
  opacity: 0;
  transform: translateY(10px) scale(0.98);
}

.note-slash-menu {
  position: fixed;
  z-index: 120;
  width: 312px;
  max-height: 410px;
  overflow-y: auto;
  padding: 6px;
  border: 1px solid rgba(78, 91, 127, 0.16);
  border-radius: 12px;
  background: rgba(254, 254, 255, 0.98);
  box-shadow: 0 18px 48px rgba(24, 32, 57, 0.2);
  backdrop-filter: blur(18px);
}

.note-slash-menu header {
  padding: 5px 8px 7px;
  color: #9aa1b0;
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.1em;
}

.note-slash-menu > button {
  display: grid;
  grid-template-columns: 36px minmax(0, 1fr) auto;
  gap: 7px;
  width: 100%;
  padding: 7px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #596176;
  text-align: left;
  cursor: pointer;
}

.note-slash-menu > button:hover,
.note-slash-menu > button.active {
  background: rgba(91, 123, 255, 0.07);
}

.note-slash-menu > button > span {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border-radius: 7px;
  background: rgba(91, 123, 255, 0.08);
  color: #566bc6;
  font-size: 10px;
  font-weight: 700;
}

.note-slash-menu strong {
  font-size: calc(var(--wb-font-scale) * 10.5px);
}

.note-slash-menu small {
  overflow: hidden;
  color: #9aa1b0;
  font-size: calc(var(--wb-font-scale) * 8.5px);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.note-slash-enter-active,
.note-slash-leave-active {
  transition: opacity 100ms ease;
}

.note-slash-enter-from,
.note-slash-leave-to {
  opacity: 0;
}

:global(.dark-mode) .notes-workspace {
  --note-ink: #e7eaf3;
  --note-muted: #9ba3b7;
  --note-line: rgba(255, 255, 255, 0.09);
}

:global(.dark-mode) .notes-layout {
  background: linear-gradient(90deg, rgba(27, 31, 44, 0.96), rgba(32, 36, 50, 0.92));
}

:global(.dark-mode) .notes-index,
:global(.dark-mode) .note-editor {
  background: rgba(25, 29, 41, 0.9);
}

:global(.dark-mode) .note-editor-head,
:global(.dark-mode) .note-section-tabs {
  background: rgba(29, 33, 46, 0.94);
}

:global(.dark-mode) .note-format-toolbar {
  border-color: rgba(255, 255, 255, 0.09);
  background: rgba(33, 38, 52, 0.96);
  box-shadow: 0 7px 20px rgba(0, 0, 0, 0.22);
}

:global(.dark-mode) .note-format-context,
:global(.dark-mode) .note-format-size,
:global(.dark-mode) .note-format-clear {
  color: #a9b1c2;
}

:global(.dark-mode) .note-format-buttons button,
:global(.dark-mode) .note-format-size select {
  color: #d7ddea;
}

:global(.dark-mode) .note-format-buttons button:hover:not(:disabled),
:global(.dark-mode) .note-format-buttons button.active,
:global(.dark-mode) .note-format-clear:hover:not(:disabled) {
  border-color: rgba(122, 146, 255, 0.2);
  background: rgba(122, 146, 255, 0.12);
  color: #aebfff;
}

:global(.dark-mode) .notes-search,
:global(.dark-mode) .note-list-card.active,
:global(.dark-mode) .note-table-editor td,
:global(.dark-mode) .note-image-block input,
:global(.dark-mode) .note-template-panel,
:global(.dark-mode) .note-template-grid > button,
:global(.dark-mode) .note-new-title input {
  border-color: rgba(255, 255, 255, 0.09);
  background: rgba(37, 42, 58, 0.9);
}

:global(.dark-mode) .note-list-copy strong,
:global(.dark-mode) .note-title-input,
:global(.dark-mode) .note-section-head input,
:global(.dark-mode) .note-paragraph,
:global(.dark-mode) .note-notebook,
:global(.dark-mode) .note-callout,
:global(.dark-mode) .note-heading-editor input,
:global(.dark-mode) .note-list-item input[type="text"],
:global(.dark-mode) .note-quote textarea,
:global(.dark-mode) .note-quote input {
  color: #e2e6f0;
}

:global(.dark-mode) .note-table-editor th {
  background: rgba(255, 255, 255, 0.055);
}

:global(.dark-mode) .note-quote {
  background: rgba(255, 255, 255, 0.035);
}

:global(.dark-mode) .note-folders > button.active,
:global(.dark-mode) .note-folder-row.active {
  background: rgba(91, 123, 255, 0.1);
}

:global(.dark-mode) .note-folder-actions button {
  color: #aeb6c8;
}

:global(.dark-mode) .note-agent-popover,
:global(.dark-mode) .note-slash-menu {
  border-color: rgba(255, 255, 255, 0.09);
  background: rgba(28, 32, 45, 0.97);
}

:global(.dark-mode) .note-agent-feed .role-assistant > div,
:global(.dark-mode) .note-agent-compose textarea {
  border-color: rgba(255, 255, 255, 0.08);
  background: rgba(255, 255, 255, 0.055);
  color: #dce1ec;
}

@media (max-width: 1050px) {
  .notes-layout {
    grid-template-columns: 210px minmax(0, 1fr);
  }

  .note-code-grid {
    grid-template-columns: 1fr;
  }

  .note-code-grid textarea {
    border-right: 0;
    border-bottom: 1px solid rgba(255, 255, 255, 0.07);
  }
}

@media (max-width: 760px) {
  .notes-heading {
    align-items: flex-start;
    flex-direction: column;
  }

  .notes-layout {
    grid-template-columns: 1fr;
  }

  .notes-index {
    max-height: 260px;
    border-right: 0;
    border-bottom: 1px solid var(--note-line);
  }

  .note-editor-head,
  .note-sections,
  .note-section-tabs,
  .note-editor-foot {
    padding-left: 16px;
    padding-right: 16px;
  }

  .note-format-toolbar {
    max-width: calc(100% - 32px);
    margin-right: 16px;
  }

  .note-meta-row,
  .note-editor-foot {
    align-items: flex-start;
    flex-direction: column;
  }

  .note-template-grid {
    grid-template-columns: 1fr;
  }
}

:global(.note-slash-menu strong) {
  font-size: 13px !important;
}

:global(.note-slash-menu small) {
  font-size: 10px !important;
}

:global(.note-slash-menu header) {
  font-size: 9px !important;
}
</style>
