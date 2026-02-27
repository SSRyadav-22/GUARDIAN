document.addEventListener("DOMContentLoaded", () => {
    let globalSessionLogs = []; // Stores logs so the sidebar can access them
    
    // --- LOGIN LOGIC ---
    const loginForm = document.getElementById("loginForm");
    
    if (loginForm) {
        loginForm.addEventListener("submit", (e) => {
            e.preventDefault();
            const username = document.getElementById("username").value;
            const password = document.getElementById("password").value;
            const errorMsg = document.getElementById("errorMessage");

            // Simple hardcoded login for hackathon demo purposes
            if (username === "admin" && password === "admin123") {
                window.location.href = "dashboard.html";
            } else {
                errorMsg.textContent = "Invalid Admin ID or Password.";
            }
        });
    }

    // --- DASHBOARD LOGIC ---
    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
        logoutBtn.addEventListener("click", () => {
            window.location.href = "index.html";
        });
    }

    // Populate mock alerts on the dashboard
    const alertList = document.getElementById("alertList");
    if (alertList) {
        const mockAlerts = [
            { time: "Just now", type: "crash", text: "Accident Detected! IDs: 4, 7" },
            { time: "2 mins ago", type: "helmet", text: "Helmet Violation. Plate: KA01AB1234" },
            { time: "15 mins ago", type: "helmet", text: "Helmet Violation. Plate: Unreadable" },
            { time: "1 hour ago", type: "crash", text: "Accident Detected! Sent alert to nearest hospital." }
        ];

        mockAlerts.forEach(alert => {
            const li = document.createElement("li");
            const tagClass = alert.type === "crash" ? "tag-crash" : "tag-helmet";
            
            li.innerHTML = `
                <span class="alert-time">${alert.time}</span>
                <span class="${tagClass}">[${alert.type.toUpperCase()}]</span> ${alert.text}
            `;
            alertList.appendChild(li);
        });
    }

    // --- VIDEO UPLOAD & STREAM LOGIC ---
    const uploadBtn = document.getElementById("uploadBtn");
    const videoUpload = document.getElementById("videoUpload");
    const videoStatus = document.getElementById("videoStatus");
    const aiVideo = document.getElementById("aiVideo");

    if (uploadBtn && videoUpload) {
        // 1. Click the hidden file input when the button is clicked
        uploadBtn.addEventListener("click", () => {
            videoUpload.click();
        });

        // 2. Handle the file selection
        videoUpload.addEventListener("change", async (e) => {
            const file = e.target.files[0];
            if (!file) return;

            // Update UI
            videoStatus.textContent = "Uploading and Initializing AI... (Check Python Terminal!)";
            videoStatus.style.display = "block";
            
            // Hide the video player while processing
            if (aiVideo) {
                aiVideo.style.display = "none";
            }

            // Prepare the file to send to Python
            const formData = new FormData();
            formData.append("video", file);

            try {
                // Send to Flask Backend
                const response = await fetch("http://127.0.0.1:5000/upload_video", {
                    method: "POST",
                    body: formData
                });

                if (response.ok) {
                    const data = await response.json(); 
                    
                    // SAVE LOGS GLOBALLY FOR THE MODAL
                    globalSessionLogs = data.logs; 
                    
                    videoStatus.style.display = "none";
                    if (aiVideo) {
                        aiVideo.style.display = "block";
                        aiVideo.src = data.video_url + "?" + new Date().getTime(); 
                    }

                    // --- POPULATE REAL LOGS ON DASHBOARD SIDEBAR ---
                    const alertList = document.getElementById("alertList");
                    if (alertList && data.logs) {
                        alertList.innerHTML = ""; // Clear the mock alerts
                        
                        if (data.logs.length === 0) {
                            alertList.innerHTML = "<li style='padding: 1rem;'>No violations detected.</li>";
                        } else {
                            data.logs.forEach(log => {
                                const li = document.createElement("li");
                                
                                // Make it look clickable like a button
                                li.style.cursor = "pointer";
                                li.style.transition = "background 0.3s";
                                li.onmouseover = () => li.style.backgroundColor = "rgba(59, 130, 246, 0.1)"; 
                                li.onmouseout = () => li.style.backgroundColor = "transparent";
                                
                                // Open the evidence screenshot in a new tab when clicked!
                                li.onclick = () => window.open(log.image, '_blank');

                                const tagClass = log.type === "crash" ? "tag-crash" : "tag-helmet";
                                
                                li.innerHTML = `
                                    <span class="alert-time">${log.time}</span>
                                    <span class="${tagClass}">[${log.type.toUpperCase()}]</span> 
                                    ${log.text}
                                    <br><small style="color: #3b82f6; font-weight: 600; margin-top: 5px; display: inline-block;">📸 Click to view evidence</small>
                                `;
                                alertList.appendChild(li);
                            });
                        }
                    }
                }
            } catch (error) {
                console.error("Error:", error);
                videoStatus.textContent = "❌ Backend server is not running.";
            }
        });
    }

    // --- SIDEBAR VIOLATION LOGS MODAL LOGIC ---
    const viewLogsBtn = document.getElementById("viewLogsBtn");
    const logsModal = document.getElementById("logsModal");
    const closeLogsBtn = document.getElementById("closeLogsBtn");
    const logsTableBody = document.getElementById("logsTableBody");

    if (viewLogsBtn && logsModal) {
        // Open Modal when sidebar link is clicked
        viewLogsBtn.addEventListener("click", (e) => {
            e.preventDefault();
            logsModal.style.display = "block";
            
            logsTableBody.innerHTML = ""; // Clear old data
            
            if (globalSessionLogs.length === 0) {
                logsTableBody.innerHTML = "<tr><td colspan='4' style='text-align:center;'>No violations recorded in this session.</td></tr>";
            } else {
                globalSessionLogs.forEach(log => {
                    const tr = document.createElement("tr");
                    const tagClass = log.type === "crash" ? "tag-crash" : "tag-helmet";
                    
                    tr.innerHTML = `
                        <td style="font-weight:600;">${log.time}</td>
                        <td><span class="${tagClass}">[${log.type.toUpperCase()}]</span></td>
                        <td>${log.text}</td>
                        <td>
                            <a href="${log.image}" target="_blank">
                                <img src="${log.image}" class="evidence-thumb" title="Click to open full evidence">
                            </a>
                        </td>
                    `;
                    logsTableBody.appendChild(tr);
                });
            }
        });

        // Close Modal when X is clicked
        closeLogsBtn.addEventListener("click", () => {
            logsModal.style.display = "none";
        });

        // Close Modal when clicking outside the box
        window.addEventListener("click", (e) => {
            if (e.target === logsModal) {
                logsModal.style.display = "none";
            }
        });
    }
});