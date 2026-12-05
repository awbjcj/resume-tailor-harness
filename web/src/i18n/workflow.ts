import i18n from "i18next";

export const workflowEn = {
  profileReady: "Your profile is ready. You can make a resume for a job now.",
  dashboard: "Go to dashboard", returnToTask: "Return to your task", nextStep: "Next step",
  setup: "Continue setup", running: "Work is in progress", openResult: "Open result", openResults: "Open results",
  unavailable: "Couldn't open that result. Open your workspace to keep going.",
  next: { triage: "Review job", approve: "Approve for tailoring", tailor: "Tailor resume", review: "Review resume", render: "Render PDF", apply: "Prepare application", track: "View application history" },
  hint: {
    triage: "Read the job post and decide whether to keep it.",
    approve: "Approve the job to start making a resume for it.",
    tailor: "Use the facts you saved to make a resume for this job.",
    review: "Check the issues the app found. Fix them before you use this resume.",
    render: "Save the resume you picked as a PDF.",
    apply: "Your resume PDF is ready. Use the materials you picked to apply.",
    track: "See your submission or the employer's update in your application history.",
  },
  prepare: "Prepare your application", renderTask: "Render a resume", applyTask: "Prepare and record submission",
  renderHint: "Check the resume, then save it as a PDF.",
  applyHint: "When you know the application was sent, record it here.",
};

export const workflowZh: typeof workflowEn = {
  profileReady: "个人资料已准备好。现在可以为职位定制简历了。",
  dashboard: "前往概览", returnToTask: "返回原来的任务", nextStep: "下一步",
  setup: "继续设置", running: "任务正在进行", openResult: "打开结果", openResults: "查看结果",
  unavailable: "找不到之前的结果了。你可以打开工作区继续。",
  next: { triage: "查看职位", approve: "批准并准备定制", tailor: "定制简历", review: "检查简历", render: "生成 PDF", apply: "准备职位申请", track: "查看申请记录" },
  hint: {
    triage: "读一下职位描述，再决定是否保留。",
    approve: "批准这个职位，就能开始为它准备简历。",
    tailor: "用你保存的事实来写这个职位的简历。",
    review: "看看应用发现了哪些问题。改好后再用这份简历。",
    render: "把选好的简历保存为 PDF。",
    apply: "简历 PDF 已准备好。你可以用选好的材料去申请。",
    track: "你可以在申请记录里查看投递或雇主的更新。",
  },
  prepare: "准备职位申请", renderTask: "生成简历 PDF", applyTask: "准备申请并记录投递",
  renderHint: "先检查简历，再保存为 PDF。",
  applyHint: "确认申请已投递后，再来这里记录。",
};

function register() {
  i18n.addResourceBundle("en", "translation", { workflow: workflowEn }, true, true);
  i18n.addResourceBundle("zh-CN", "translation", { workflow: workflowZh }, true, true);
}

if (i18n.isInitialized) register();
else i18n.on("initialized", register);
