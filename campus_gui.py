"""Local-only desktop configuration. Never prefill or display stored credentials."""
import queue
import threading
from pathlib import Path
import sys
import tkinter as tk
from tkinter import messagebox, ttk

import campus_login as core


class SettingsWindow:
    def __init__(self, root, auto_load=True):
        self.root = root
        self.queue = queue.Queue()
        self.busy = False
        self.adapters = []
        root.title('深圳大学校园网自动认证')
        root.geometry('660x570')
        root.minsize(620, 550)
        root.protocol('WM_DELETE_WINDOW', self.close)
        style = ttk.Style(root)
        style.theme_use('vista')
        style.configure('.', font=('Microsoft YaHei UI', 10))
        frame = ttk.Frame(root, padding=24)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='校园网自动认证', font=('Microsoft YaHei UI', 19, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='首次配置后，登录 Windows 即可在后台自动检测和认证。',
                  wraplength=590).pack(anchor='w', pady=(6, 18))
        form = ttk.Frame(frame)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)
        self.username = tk.StringVar()
        self.password = tk.StringVar()
        ttk.Label(form, text='校园网账号').grid(row=0, column=0, sticky='w', padx=(0, 16), pady=7)
        self.account_entry = ttk.Entry(form, textvariable=self.username)
        self.account_entry.grid(row=0, column=1, sticky='ew', pady=7)
        ttk.Label(form, text='校园网密码').grid(row=1, column=0, sticky='w', pady=7)
        self.password_entry = ttk.Entry(form, textvariable=self.password, show='*')
        self.password_entry.grid(row=1, column=1, sticky='ew', pady=7)
        ttk.Label(form, text='物理有线网卡').grid(row=2, column=0, sticky='w', pady=7)
        self.adapter_box = ttk.Combobox(form, state='readonly')
        self.adapter_box.grid(row=2, column=1, sticky='ew', pady=7)
        ttk.Label(frame, text='密码仅在本机输入，以当前 Windows 用户加密保存。\n'
                  '学校认证接口为 HTTP，传输没有 TLS 保护；仍需有效校园网账号。',
                  wraplength=590, foreground='#555555').pack(anchor='w', pady=(14, 12))
        buttons = ttk.Frame(frame)
        buttons.pack(fill='x', pady=(0, 12))
        self.buttons = []
        for label, handler in [('保存并启用', self.save), ('查看状态', self.status),
                               ('刷新网卡', self.load_adapters), ('卸载工具', self.remove),
                               ('开源许可', self.licenses)]:
            button = ttk.Button(buttons, text=label, command=handler)
            button.pack(side='left', padx=(0, 8))
            self.buttons.append(button)
        self.output = tk.Text(frame, height=8, wrap='word', font=('Microsoft YaHei UI', 10),
                              relief='solid', borderwidth=1, padx=10, pady=8, state='disabled')
        self.output.pack(fill='both', expand=True)
        self.show('请先连接宿舍网线，再输入自己的账号密码。\n'
                  '已有配置也不会在此显示账号密码。关闭本窗口不会停止后台认证。')
        self.account_entry.focus_set()
        root.after(100, self.poll)
        if auto_load:
            root.after(150, self.load_adapters)

    def show(self, text):
        self.output.configure(state='normal')
        self.output.delete('1.0', 'end')
        self.output.insert('1.0', text)
        self.output.configure(state='disabled')

    def work(self, operation, success, pending):
        if self.busy:
            return
        self.busy = True
        for button in self.buttons:
            button.configure(state='disabled')
        self.show(pending)

        def execute():
            try:
                self.queue.put((success, operation(), None))
            except Exception as error:
                # Never emit exception messages: HTTP errors may contain secrets.
                self.queue.put((success, None, type(error).__name__))
        threading.Thread(target=execute, daemon=True).start()

    def poll(self):
        try:
            callback, value, error = self.queue.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            for button in self.buttons:
                button.configure(state='normal')
            if error:
                self.show('操作未完成（' + error + '）。\n'
                          '请检查网线、物理网卡和本机权限；升级时请关闭其他设置窗口。\n'
                          '门户不可达时，请检查校园地址是否被 TUN / VPN 路由影响。')
            else:
                callback(value)
        self.root.after(100, self.poll)

    def load_adapters(self):
        def loaded(adapters):
            self.adapters = adapters
            self.adapter_box['values'] = [a['Name'] + ' / ' + a['InterfaceDescription'] for a in adapters]
            if len(adapters) == 1:
                self.adapter_box.current(0)
                self.show('已识别一块物理有线网卡。输入账号密码后点击“保存并启用”。')
            elif adapters:
                self.adapter_box.set('')
                self.show('检测到多块物理有线网卡，请选择接着宿舍网线的那块。')
            else:
                self.adapter_box.set('')
                self.show('没有发现物理以太网卡。请检查网线、USB 网卡和驱动，再刷新。')
        self.work(core.list_adapters, loaded, '正在读取物理有线网卡，请稍候……')

    def save(self):
        account, password = self.username.get().strip(), self.password.get()
        index = self.adapter_box.current()
        if not account or not password or index < 0 or index >= len(self.adapters):
            messagebox.showinfo('请补充信息', '请输入账号密码，并选择物理有线网卡。', parent=self.root)
            return
        settings = {'adapter_guid': self.adapters[index]['Guid']}
        self.password.set('')
        self.work(lambda: core.save_configuration(account, password, settings),
                  lambda _: self.show('已保存加密凭据并启动后台程序。\n'
                                      '下次登录 Windows 后会自动运行，现在可以关闭窗口。\n'
                                      '请稍等约 20 秒，再点击“查看状态”确认门户认证结果。'),
                  '正在配置当前用户的自动认证和自启动，请稍候……')

    def status(self):
        def query():
            yes = lambda value: '是' if value else '否'
            lines = ['已保存加密凭据：' + yes(core.CONFIG.exists()),
                     '已建立登录后自启动：' + yes(core.startup_link().exists()),
                     '后台进程存在：' + yes(bool(core.worker_pids())),
                     '因认证拒绝而暂停：' + yes(core.PAUSED.exists())]
            try:
                ip = core.physical_ip()
                lines.append('校园门户认证：' + (('已认证' if core.campus_status(ip) else '未认证')
                                               if ip else '未取得物理网卡校园 IPv4'))
            except Exception as error:
                lines.append('校园门户查询失败：' + type(error).__name__)
            lines.append('状态查询不会提交账号密码或修改当前连接。')
            return '\n'.join(lines)
        self.work(query, self.show, '正在只读查询后台进程和校园门户，请稍候……')

    def remove(self):
        if not messagebox.askyesno('卸载工具', '停止本工具并删除加密凭据、日志和自启动？\n'
                                   '不会注销当前校园网会话。', parent=self.root):
            return
        self.password.set('')
        self.work(core.uninstall,
                  lambda _: self.show('已停止后台程序并删除凭据、日志和自启动。\n'
                                      '若从安装目录打开本窗口，EXE 会因正在使用而保留；\n'
                                      '关闭窗口后可手动删除该 EXE 和下载文件。'),
                  '正在卸载本工具，请稍候……')

    def close(self):
        if self.busy:
            messagebox.showinfo('请稍候', '当前操作完成后即可关闭。', parent=self.root)
            return
        self.password.set('')
        self.root.destroy()

    def licenses(self):
        bundled = Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / 'licenses' / 'THIRD_PARTY_LICENSES.txt'
        local = Path(__file__).parent / 'LICENSE'
        path = bundled if bundled.exists() else local
        window = tk.Toplevel(self.root)
        window.title('开源许可与第三方声明')
        window.geometry('740x520')
        ttk.Label(window, text='源码：https://github.com/ZQ-UMR/szu-campus-auto-login', padding=12).pack(anchor='w')
        from tkinter.scrolledtext import ScrolledText
        text = ScrolledText(window, wrap='word', padx=12, pady=12)
        text.pack(fill='both', expand=True)
        text.insert('1.0', path.read_text('utf-8') if path.exists() else '请参阅项目仓库 LICENSE 与 NOTICE.md。')
        text.configure(state='disabled')


def main():
    root = tk.Tk()
    SettingsWindow(root)
    root.mainloop()
