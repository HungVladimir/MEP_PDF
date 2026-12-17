<template>
    <div class="mep-container" :class="{ 'theme-dark': isDarkMode, 'theme-light': !isDarkMode }">
        <!-- 1. KHỐI THẺ KPI THỐNG KÊ 5 THẺ TƯƠNG TÁC -->
        <div class="kpi-cards-grid">
            <div class="kpi-card" :class="{ active: activeKpiFilter === 'ALL' }" @click="handleKpiFilter('ALL')">
                <div class="kpi-icon total"><i class="bi bi-stack"></i></div>
                <div class="kpi-info">
                    <div class="kpi-val">{{ kpiStats.total }}</div>
                    <div class="kpi-label">Tổng số hồ sơ</div>
                </div>
            </div>
            <div class="kpi-card" :class="{ active: activeKpiFilter === 'OK' }" @click="handleKpiFilter('OK')">
                <div class="kpi-icon ok"><i class="bi bi-check2-circle"></i></div>
                <div class="kpi-info">
                    <div class="kpi-val text-success">{{ kpiStats.ok }}</div>
                    <div class="kpi-label">Khớp 100% (0 lỗi)</div>
                </div>
            </div>
            <div class="kpi-card" :class="{ active: activeKpiFilter === 'ERR' }" @click="handleKpiFilter('ERR')">
                <div class="kpi-icon err"><i class="bi bi-exclamation-triangle"></i></div>
                <div class="kpi-info">
                    <div class="kpi-val text-danger">{{ kpiStats.err }}</div>
                    <div class="kpi-label">Có sai lệch</div>
                </div>
            </div>
            <div class="kpi-card" :class="{ active: activeKpiFilter === 'RUNNING' }"
                @click="handleKpiFilter('RUNNING')">
                <div class="kpi-icon running"><i class="bi bi-gear-wide-connected"></i></div>
                <div class="kpi-info">
                    <div class="kpi-val text-warning">{{ kpiStats.running }}</div>
                    <div class="kpi-label">Đang đối soát AI</div>
                </div>
            </div>
            <div class="kpi-card" :class="{ active: activeKpiFilter === 'WAITING' }"
                @click="handleKpiFilter('WAITING')">
                <div class="kpi-icon waiting"><i class="bi bi-hourglass-split"></i></div>
                <div class="kpi-info">
                    <div class="kpi-val text-muted">{{ kpiStats.waiting }}</div>
                    <div class="kpi-label">Chờ duyệt / Mới</div>
                </div>
            </div>
        </div>

        <!-- 2. THANH TÌM KIẾM & BỘ LỌC (TOP FILTER FLUID RESPONSIVE) -->
        <div class="toolbar">
            <el-select v-model="selectedStatus" placeholder="Chọn Trạng Thái" clearable class="toolbar-select"
                :disabled="hasDrafts">
                <el-option v-for="item in statusOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>

            <el-date-picker v-model="selectedMonth" type="month" placeholder="Chọn Tháng Kiểm Tra"
                value-format="YYYY-MM" class="toolbar-date" :disabled="hasDrafts" />

            <!-- THANH TÌM KIẾM ĐA NĂNG MỤC 8 (OMNI SEARCH: WO, TÊN CV, PIC, BỘ PHẬN) -->
            <el-input v-model="searchKeyword" placeholder="Tìm theo số WO, tên công việc, người phụ trách, bộ phận..."
                clearable class="toolbar-search" :disabled="hasDrafts"
                @keydown.enter="submitSearch" @clear="submitSearch" @compositionstart="beginSearchComposition"
                @compositionend="endSearchComposition" />
        </div>

        <!-- 3. THANH CÔNG CỤ QUẢN TRỊ BẢNG (ACTION BAR THEO THỨ TỰ & MÀU SẮC UX CHUẨN) -->
        <div class="table-action-bar">
            <div class="total-count">
                <i class="bi bi-layers text-primary me-1"></i> Total: <span class="count-number">{{ total }} rows</span>
                <!-- Hiển thị badge phân quyền: Admin vs Người xem -->
                <!-- <el-tag :type="isAdmin ? 'success' : 'info'" size="small" class="ms-3 permission-tag" effect="plain"
                    style="font-weight: 600;">
                    <i :class="isAdmin ? 'bi bi-shield-check text-success' : 'bi bi-eye text-secondary'"
                        class="me-1"></i>
                    {{ userPermissions.role_name || (isAdmin ? 'Quản trị viên (Admin)' : 'Người dùng (User)') }}
                </el-tag> -->
            </div>

            <div class="action-buttons">
                <!-- 1. NÚT RELOAD (LÀM MỚI BẢNG) -->
                <el-button :size="buttonSize" class="btn-reload" :disabled="hasDrafts" :loading="isLoading"
                    @click="submitSearch">
                    <i class="bi bi-arrow-repeat me-1"></i> Reload
                </el-button>

                <!-- 2. NÚT INSERT (THÊM DÒNG MỚI VÀO CUỐI BẢNG - CHỈ HIỂN THỊ KHI CÓ QUYỀN SỬA) -->
                <el-button v-if="canEdit" :size="buttonSize" class="btn-insert" @click="handleInsert">
                    <i class="bi bi-plus-circle me-1"></i> Insert
                </el-button>

                <!-- 3. NÚT SAVE (LƯU VÀO DB - CHỈ HIỂN THỊ KHI CÓ QUYỀN SỬA) -->
                <el-button v-if="canEdit" type="primary" :size="buttonSize" class="btn-save" :loading="isSaving"
                    @click="handleSave">
                    <i class="bi bi-floppy me-1"></i> Save
                </el-button>

                <el-button v-if="canEdit" :size="buttonSize" :disabled="!hasDrafts || isSaving" @click="cancelEdits">
                    Cancel
                </el-button>

                <el-button :size="buttonSize" class="btn-export" :loading="isExportingTasks" :disabled="hasDrafts"
                    title="Xuất các hồ sơ trên trang hiện tại" @click="handleExportTasks">
                    <i class="bi bi-box-arrow-in-down me-1"></i> Export Excel
                </el-button>

                <el-button v-if="canUpload" :size="buttonSize" type="warning" plain
                    :loading="isStoppingAI" :disabled="!selectedJobToStop || hasDrafts" @click="handleStopAI">
                    <i class="bi bi-stop-circle me-1"></i> Stop AI
                </el-button>

                <!-- VẠCH NGĂN CÁCH NHẸ TRÁNH BẤM NHẦM NÚT XÓA -->
                <span v-if="canDelete" class="btn-divider"></span>

                <!-- 5. NÚT DELETE (XÓA DÒNG - CHỈ HIỂN THỊ KHI CÓ QUYỀN XÓA) -->
                <el-button v-if="canDelete" type="danger" :size="buttonSize" class="btn-delete"
                    :disabled="hasDrafts || selectedRows.length === 0 || selectedRows.some(row => pendingUploads.has(row.KEYID))"
                    @click="handleDelete">
                    <i class="bi bi-dash-circle me-1"></i> Delete
                </el-button>
            </div>
        </div>

        <!-- 4. BẢNG DỮ LIỆU ĐỐI SOÁT (TABLE GRID HỖ TRỢ INLINE EDIT & STICKY COLUMNS) -->
        <div ref="tableViewport" class="table-container">
            <el-table ref="tableRef" :data="tableData" border max-height="clamp(280px, 65vh, 660px)" size="small" style="width: 100%"
                show-overflow-tooltip empty-text="Không có dữ liệu đối soát" @selection-change="handleSelectionChange">
                <!-- CỘT CHECKBOX CHỌN DÒNG (STICKY LEFT) -->
                <el-table-column type="selection" width="42" align="center" :fixed="fixedLeft" />

                <!-- CỘT STT (STICKY LEFT) -->
                <el-table-column prop="STT" label="STT" width="46" align="center" :fixed="fixedLeft" />

                <!-- CỘT: SỐ CÔNG VIỆC (SỐ WO) - DOUBLE-CLICK CHỈNH SỬA TRỰC TIẾP TRÊN Ô -->
                <el-table-column prop="KEYID" label="SỐ WO" width="140" sortable align="center"
                    :fixed="fixedLeft">
                    <template #default="{ row }">
                        <el-input v-if="row.isNew || row.isEditing" :disabled="isSaving" v-model="row.KEYID"
                            placeholder="Nhập số WO..." size="mini" class="inline-input"
                            @focus="handleKeyidFocus(row)" />
                        <span v-else class="font-bold font-mono text-wo-code cursor-pointer"
                            @dblclick="startEditKeyid(row)"
                            :title="row.STATUS === 'RUNNING' ? 'Không thể sửa khi đang chạy' : 'Bấm đúp chuột để chỉnh sửa số WO'">{{
                                row.KEYID }}</span>
                    </template>
                </el-table-column>

                <!-- CỘT: TÊN CÔNG VIỆC (TĂNG ĐỘ RỘNG ĐỂ KHÔNG BỊ RỚT DÒNG) -->
                <el-table-column prop="TASK_NAME" label="TÊN CÔNG VIỆC" min-width="205">
                    <template #default="{ row }">
                        <el-input v-if="row.isNew || row.isEditing" :disabled="isSaving" v-model="row.TASK_NAME"
                            placeholder="Tên công việc..." size="mini" class="inline-input" />
                        <span v-else class="cell-text" @dblclick="handleRowDoubleClick(row)"
                            title="Bấm đúp chuột để chỉnh sửa">{{
                                row.TASK_NAME || '-' }}</span>
                    </template>
                </el-table-column>

                <!-- CỘT: THÁNG KIỂM TRA (THÁNG KT - HỖ TRỢ CHỌN LỊCH TYPE=MONTH) -->
                <el-table-column prop="PAYMENT_MONTH" label="THÁNG KT" width="116" align="center" sortable>
                    <template #default="{ row }">
                        <el-date-picker v-if="row.isNew || row.isEditing" v-model="row.PAYMENT_MONTH" type="month"
                            placeholder="YYYY-MM" value-format="YYYY-MM" size="mini"
                            :disabled="isSaving || row.STATUS === 'RUNNING'" class="inline-input" style="width: 100%" />
                        <span v-else class="cell-text" :class="{ 'cursor-not-allowed': row.STATUS === 'RUNNING' }"
                            @dblclick="handleMonthDoubleClick(row)"
                            :title="row.STATUS === 'RUNNING' ? 'Không thể đổi tháng khi AI đang chạy' : 'Bấm đúp chuột để chỉnh sửa'">
                            {{ row.PAYMENT_MONTH || '-' }}
                        </span>
                    </template>
                </el-table-column>

                <!-- CỘT: NGƯỜI PHỤ TRÁCH (PIC) -->
                <el-table-column prop="PIC" label="NGƯỜI PHỤ TRÁCH" min-width="150" align="center">
                    <template #default="{ row }">
                        <el-input v-if="row.isNew || row.isEditing" :disabled="isSaving" v-model="row.PIC"
                            placeholder="PIC..." size="mini" class="inline-input" />
                        <span v-else class="cell-text" @dblclick="handleRowDoubleClick(row)"
                            title="Bấm đúp chuột để chỉnh sửa">{{
                                row.PIC || '-' }}</span>
                    </template>
                </el-table-column>

                <!-- CỘT: GROUP (CHỌN GROUP ĐỂ LỌC PART TƯƠNG ỨNG) -->
                <el-table-column prop="GROUP_NAME" label="GROUP" min-width="108" align="center">
                    <template #default="{ row }">
                        <el-select v-if="row.isNew || row.isEditing" :disabled="isSaving" v-model="row.GROUP_NAME"
                            placeholder="Chọn Group..." size="mini" filterable clearable @change="onGroupChange(row)">
                            <el-option v-for="g in groupOptions" :key="g.value" :label="g.label" :value="g.value" />
                        </el-select>
                        <span v-else class="cell-text" @dblclick="handleRowDoubleClick(row)"
                            title="Bấm đúp chuột để chỉnh sửa">
                            {{ row.GROUP_NAME || '-' }}
                        </span>
                    </template>
                </el-table-column>

                <!-- CỘT: PART (PHỤ THUỘC VÀO GROUP ĐÃ CHỌN) -->
                <el-table-column prop="PART_NAME" label="PART" min-width="132" align="center">
                    <template #default="{ row }">
                        <el-select v-if="row.isNew || row.isEditing" :disabled="isSaving" v-model="row.PART_NAME"
                            :placeholder="row.GROUP_NAME ? 'Chọn Part...' : 'Chọn Group trước'" size="mini" filterable
                            clearable>
                            <el-option v-for="p in getPartsByGroup(row.GROUP_NAME)" :key="p.value" :label="p.label"
                                :value="p.value" />
                        </el-select>
                        <span v-else class="cell-text" @dblclick="handleRowDoubleClick(row)"
                            title="Bấm đúp chuột để chỉnh sửa">
                            {{ row.PART_NAME || '-' }}
                        </span>
                    </template>
                </el-table-column>

                <!-- CỘT: TRẠNG THÁI (STATUS) -->
                <el-table-column prop="STATUS" label="TRẠNG THÁI" width="120" align="center" sortable>
                    <template #default="{ row }">
                        <el-tag v-if="row.STATUS === 'COMPLETED'" type="success" effect="light">Hoàn Tất</el-tag>
                        <div v-else-if="row.STATUS === 'RUNNING'" class="progress-cell">
                            <el-tag type="warning" effect="dark" size="mini">
                                {{ isStopping(row) ? 'Đang dừng' : 'Đang Xử Lý' }}
                            </el-tag>
                            <el-progress :percentage="Number(row.PROGRESS) || 0" :stroke-width="6" :show-text="true"
                                class="progress-bar-inline" />
                        </div>
                        <el-tag v-else-if="row.STATUS === 'WAITING'" type="info">Chờ Duyệt</el-tag>
                        <el-tag v-else-if="row.STATUS === 'STOPPED'" type="info">Đã dừng AI</el-tag>
                        <el-tag v-else-if="row.STATUS === 'CANCEL'" type="danger">Thất Bại</el-tag>
                        <el-tag v-else type="info">{{ row.STATUS || 'Mới' }}</el-tag>
                    </template>
                </el-table-column>

                <!-- CỘT: KẾT QUẢ KIỂM TRA (CLICK VÀO BADGE ĐỂ MỞ MODAL SOI CHI TIẾT) -->
                <el-table-column label="KẾT QUẢ KIỂM TRA" width="134" align="center">
                    <template #default="{ row }">
                        <div v-if="row.STATUS === 'COMPLETED'">
                            <el-tag :type="Number(row.ERROR_COUNT) === 0 ? 'success' : 'danger'" effect="light"
                                class="cursor-pointer result-tag-badge"
                                :title="`Bấm để xem chi tiết đối soát ${row.KEYID}`" @click="openDetailModal(row)">
                                {{ Number(row.ERROR_COUNT) === 0 ? '✅ Khớp 100%' : `❌ Lệch ${row.ERROR_COUNT} lỗi` }}
                            </el-tag>
                        </div>
                        <div v-else-if="row.STATUS === 'RUNNING'" class="text-warning processing-label">
                            <i class="el-icon-loading"></i> {{ isStopping(row) ? 'Đang dừng AI…' : 'Đang đối soát...' }}
                        </div>
                        <div v-else-if="row.STATUS === 'CANCEL'">
                            <el-tag type="danger" size="mini" class="cursor-pointer" @click="openDetailModal(row)">
                                ❌ Lỗi xử lý
                            </el-tag>
                        </div>
                        <span v-else class="text-muted">-</span>
                    </template>
                </el-table-column>

                <!-- CỘT: CHI TIẾT BÁO CÁO & DUYỆT (STICKY RIGHT GIÚP THAO TÁC DUYỆT / TẢI BÁO CÁO TỨC THÌ) -->
                <el-table-column label="CHI TIẾT BÁO CÁO" width="150" align="center" :fixed="fixedRight">
                    <template #default="{ row }">
                        <div v-if="row.STATUS === 'COMPLETED'">
                            <!-- Nút tải file báo cáo -->
                            <div v-if="row.RESULT_LINK" style="margin-bottom: 3px;">
                                <el-button type="text" size="small" class="download-btn"
                                    @click="handleDownloadFile(row)">
                                    📥 Tải Báo Cáo
                                </el-button>
                            </div>
                        </div>
                        <div v-else-if="row.STATUS === 'CANCEL'" class="row-cancel-box">
                            <span class="text-reason" :title="row.REASON">{{ row.REASON || 'Xử lý thất bại' }}</span>
                            <el-button size="mini" class="btn-rerun-mini mt-1" @click="handleRerun(row)">
                                🔄 Chạy lại AI
                            </el-button>
                        </div>
                        <span v-else-if="row.REASON" class="text-reason">{{ row.REASON }}</span>
                        <span v-else class="text-muted">-</span>
                    </template>
                </el-table-column>
                <el-table-column label="TÀI LIỆU ĐÍNH KÈM" width="142" align="center" :fixed="fixedRight">
                    <template #default="{ row }">
                        <el-button v-if="canDownloadInput(row)" type="text" size="small" class="download-btn"
                            :loading="downloadingInputs.has(row.KEYID)" @click="handleDownloadInput(row)">
                            Tải tài liệu gốc
                        </el-button>
                        <span v-else class="text-muted">—</span>
                    </template>
                </el-table-column>
                <el-table-column label="UPLOAD" width="108" align="center" :fixed="fixedRight">
                    <template #default="{ row }">
                        <el-upload :show-file-list="false" :auto-upload="false" accept=".xlsx,.xlsm"
                            :on-change="(file) => handleUploadExcel(file, row)"
                            :disabled="!canUpload || row.STATUS === 'RUNNING' || row.isNew || row.isEditing">
                            <el-button class="btn-upload-file" :size="buttonSize" :loading="row.STATUS === 'RUNNING'"
                                :disabled="!canUpload || row.STATUS === 'RUNNING' || row.isNew || row.isEditing"
                                :title="!canUpload ? 'Bạn không có quyền tải file lên' : ''">
                                <i v-if="row?.STATUS !== 'RUNNING'" class="bi bi-cloud-arrow-up me-1"></i>
                                {{ row.STATUS === 'RUNNING' ? 'Đang chạy...' : 'Upload' }}
                            </el-button>
                        </el-upload>
                    </template>
                </el-table-column>
            </el-table>

            <!-- 5. THANH PHÂN TRANG -->
            <div class="pagination-bar">
                <el-button size="small" @click="goFirst" :disabled="page === 1">First</el-button>
                <el-pagination :disabled="hasDrafts" v-model:current-page="page" v-model:page-size="pageSize"
                    :page-sizes="[20, 30, 50, 100]" :total="total" :pager-count="compactPagination ? 5 : 7"
                    :layout="compactPagination ? 'total, sizes, prev, pager, next' : 'total, sizes, prev, pager, next, jumper'"
                    @current-change="handlePageChange" @size-change="handleSizeChange" />
                <el-button size="small" @click="goLast" :disabled="page >= totalPages">Last</el-button>
            </div>
        </div>

        <!-- 6. DIALOG CHI TIẾT ĐỐI SOÁT (XEM LỖI, BẢN VẼ, SOI ẢNH, LOG VÀ DUYỆT -->
        <el-dialog v-model="showDetailDialog" :title="`📋 Chi Tiết Đối Soát Hồ Sơ: ${currentTask?.KEYID || ''}`"
            width="min(1480px, calc(100% - 24px))" top="clamp(8px, 2vh, 20px)"
            :before-close="handleCloseDetailDialog" destroy-on-close
            :custom-class="isDarkMode ? 'mep-detail-dialog theme-dark' : 'mep-detail-dialog theme-light'"
            :class="isDarkMode ? 'mep-detail-dialog theme-dark' : 'mep-detail-dialog theme-light'">
            <div v-if="detailLoading" class="detail-loading-box">
                <i class="bi bi-arrow-repeat mep-spin-icon text-primary"
                    style="font-size: 36px; display: inline-block;"></i>
                <p class="loading-desc">Đang tải và đồng bộ kết quả đối soát AI...</p>
            </div>

            <div v-else-if="currentDetail" class="detail-body">
                <!-- HEADER SUMMARY CARD -->
                <div class="detail-header-card">
                    <div class="dh-title">
                        <h3><i class="bi bi-file-earmark-spreadsheet text-primary me-2"></i>{{ currentTask?.TASK_NAME ||
                            'Chưa đặt tên công việc' }}</h3>
                        <div class="dh-meta">
                            <span><b>Mã WO:</b> <span class="font-mono text-cyan">{{ currentTask?.KEYID }}</span></span>
                            <span><b>PIC:</b> {{ currentTask?.PIC || '—' }}</span>
                            <span><b>Phần việc:</b> {{ currentTask?.PART_NAME }} / {{ currentTask?.GROUP_NAME }}</span>
                            <span><b>Tháng Kiểm Tra:</b> {{ currentTask?.PAYMENT_MONTH }}</span>
                        </div>
                    </div>
                    <div class="dh-badges">
                        <el-tag v-if="currentTask?.STATUS === 'COMPLETED'" type="success"
                            effect="dark">COMPLETED</el-tag>
                        <el-tag v-else-if="currentTask?.STATUS === 'RUNNING'" type="warning"
                            effect="dark">{{ isStopping(currentTask) ? 'Đang dừng AI' : 'RUNNING' }}</el-tag>
                        <el-tag v-else-if="currentTask?.STATUS === 'STOPPED'" type="info" effect="dark">Đã dừng AI</el-tag>
                        <el-tag v-else-if="currentTask?.STATUS === 'CANCEL'" type="danger" effect="dark">CANCEL</el-tag>
                        <el-tag v-else type="info" effect="dark">{{ currentTask?.STATUS }}</el-tag>

                        <el-tag v-if="currentTask?.REVIEW_DECISION === 'APPROVED'" type="success" effect="plain"
                            class="ms-1" :title="currentTask?.REVIEW_BY ? `Duyệt bởi: ${currentTask.REVIEW_BY}` : ''">
                            ĐÃ DUYỆT {{ currentTask?.REVIEW_BY ? `(${currentTask.REVIEW_BY})` : '' }}
                        </el-tag>
                        <el-tag v-else-if="currentTask?.REVIEW_DECISION === 'REJECTED'" type="danger" effect="plain"
                            class="ms-1" :title="currentTask?.REVIEW_BY ? `Từ chối bởi: ${currentTask.REVIEW_BY}` : ''">
                            TỪ CHỐI {{ currentTask?.REVIEW_BY ? `(${currentTask.REVIEW_BY})` : '' }}
                        </el-tag>
                        <!-- <el-tag v-else type="warning" effect="plain" class="ms-1">CHỜ DUYỆT</el-tag> -->
                    </div>
                </div>

                <!-- 4 THẺ THỐNG KÊ NHANH TRONG MODAL -->
                <div class="modal-stats-grid">
                    <div class="m-stat" :class="currentDetail.error_count > 0 ? 'border-err' : 'border-ok'">
                        <b :class="currentDetail.error_count > 0 ? 'text-danger' : 'text-success'">
                            {{ currentDetail.error_count }}
                        </b>
                        <span>Số lỗi phát hiện</span>
                    </div>
                    <div v-if="currentDetail.detail_available" class="m-stat">
                        <b>{{ currentDetail.drawings_count }}</b>
                        <span>Bản vẽ AI bóc tách</span>
                    </div>
                    <div v-if="currentDetail.detail_available" class="m-stat">
                        <b>{{ currentDetail.total_items }}</b>
                        <span>Dòng vật tư kiểm tra</span>
                    </div>
                    <div v-if="currentDetail.detail_available" class="m-stat"
                        :class="matchRate.isOk ? 'border-ok' : (matchRate.isWarn ? 'border-warn' : 'border-err')">
                        <b
                            :class="matchRate.isOk ? 'text-success' : (matchRate.isWarn ? 'text-warning' : 'text-danger')">
                            {{ matchRate.text }}
                        </b>
                        <span :title="matchRate.description">Tỷ lệ đạt chuẩn ({{ matchRate.countText
                            }})</span>
                    </div>
                </div>

                <!-- PHÂN LOẠI LỖI (ERROR BREAKDOWN BADGES) -->
                <div v-if="errorTypeEntries.length > 0" class="error-breakdown-row">
                    <span class="breakdown-label">Phân loại sai lệch:</span>
                    <el-tag v-for="[type, count] in errorTypeEntries" :key="type"
                        :type="type.includes('Phụ trội') ? 'warning' : (type.includes('Ghi chú') ? 'info' : 'danger')"
                        effect="light" class="me-2 mb-1">
                        {{ type }}: <b>{{ count }}</b>
                    </el-tag>
                </div>

                <!-- CÁC TAB CHI TIẾT -->
                <el-tabs v-model="activeDetailTab" type="border-card" class="detail-tabs">
                    <!-- TAB 1: DANH SÁCH LỖI PHÁT HIỆN -->
                    <el-tab-pane name="errors">
                        <template #label>
                            <span><i class="bi bi-exclamation-triangle-fill text-danger me-1"></i> Danh Sách Lỗi ({{
                                currentDetail.errors?.length || 0 }})</span>
                        </template>
                        <div v-if="!currentDetail.detail_available" class="p-4 text-center text-muted">
                            Chưa tải được chi tiết từng lỗi của hồ sơ này.
                        </div>
                        <div v-else-if="currentDetail.errors.length === 0" class="clean-state-box">
                            <i class="bi bi-check-circle-fill text-success" style="font-size: 42px;"></i>
                            <h4>Tuyệt vời! Không phát hiện lỗi sai lệch nào</h4>
                            <p class="text-muted">Tất cả số lượng vật tư giữa Dự toán nhà thầu và Bản vẽ thiết kế bóc
                                tách khớp 100%.</p>
                        </div>
                        <el-table v-else :data="currentDetail.errors" border size="small"
                            max-height="clamp(260px, 48vh, 510px)" style="width: 100%">
                            <el-table-column prop="id" label="#" width="42" align="center" />
                            <el-table-column prop="type" label="Phân loại lỗi" min-width="164">
                                <template #default="{ row }">
                                    <el-tag v-if="row.type.includes('Phụ trội')" type="warning" size="mini">{{ row.type
                                        }}</el-tag>
                                    <el-tag v-else-if="row.type.includes('Ghi chú')" type="info" size="mini">{{ row.type
                                        }}</el-tag>
                                    <el-tag
                                        v-else-if="row.type.includes('Chỉ có ở bản vẽ') || row.type.includes('mồ côi')"
                                        type="danger" effect="plain" size="mini">{{ row.type }}</el-tag>
                                    <el-tag v-else type="danger" size="mini">{{ row.type }}</el-tag>
                                </template>
                            </el-table-column>
                            <el-table-column prop="dwg" label="Bản vẽ" width="96" align="center" show-overflow-tooltip />
                            <el-table-column prop="code" label="Mã SDAC" width="128" align="center">
                                <template #default="{ row }"><b class="font-mono">{{ row.code }}</b></template>
                            </el-table-column>
                            <el-table-column prop="name" label="Tên vật tư" min-width="142" show-overflow-tooltip />
                            <el-table-column prop="unit" label="ĐVT" width="56" align="center" />
                            <el-table-column prop="vendor_qty" label="KL thanh toán" width="102" align="center" />
                            <el-table-column prop="ai_qty" label="SL Bản vẽ (AI)" width="102" align="center" />
                            <el-table-column prop="diff" label="Chênh lệch" min-width="132" align="center">
                                <template #default="{ row }">
                                    <el-tag v-if="String(row.diff).includes('Thiếu')" type="danger" size="mini"
                                        effect="dark" style="font-weight: 700; border-radius: 4px;">
                                        <i class="bi bi-arrow-down-right me-1"></i>{{ row.diff }}
                                    </el-tag>
                                    <el-tag v-else-if="String(row.diff).includes('Thừa')" type="warning" size="mini"
                                        effect="dark" style="font-weight: 700; border-radius: 4px;">
                                        <i class="bi bi-arrow-up-right me-1"></i>{{ row.diff }}
                                    </el-tag>
                                    <el-tag
                                        v-else-if="String(row.diff).includes('Lệch PT') || String(row.diff).includes('Phụ trội')"
                                        type="warning" size="mini" effect="plain"
                                        style="font-weight: 700; border-radius: 4px;">
                                        <i class="bi bi-percent me-1"></i>{{ row.diff }}
                                    </el-tag>
                                    <el-tag
                                        v-else-if="String(row.diff).includes('Lệch RM') || String(row.diff).includes('Ghi chú')"
                                        type="info" size="mini" effect="plain"
                                        style="font-weight: 700; border-radius: 4px;">
                                        <i class="bi bi-tag me-1"></i>{{ row.diff }}
                                    </el-tag>
                                    <el-tag
                                        v-else-if="String(row.diff).includes('Chỉ có ở bản vẽ') || String(row.diff).includes('mồ côi')"
                                        type="danger" size="mini" effect="plain"
                                        style="font-weight: 700; border-radius: 4px;">
                                        <i class="bi bi-exclamation-circle me-1"></i>{{ row.diff }}
                                    </el-tag>
                                    <el-tag v-else-if="String(row.diff).includes('Lệch')" type="danger" size="mini"
                                        effect="dark" style="font-weight: 700; border-radius: 4px;">
                                        <i class="bi bi-exclamation-triangle me-1"></i>{{ row.diff }}
                                    </el-tag>
                                    <span v-else class="text-danger font-bold">{{ row.diff }}</span>
                                </template>
                            </el-table-column>
                            <el-table-column prop="msg" label="Chi tiết đối chiếu" min-width="250"
                                class-name="detail-note-cell" />
                        </el-table>
                    </el-tab-pane>

                    <!-- ================================================================= -->
                    <!-- TAB 2: ĐỐI CHIẾU THEO TỪNG BẢN VẼ (ĐÃ TỐI ƯU GIAO DIỆN DỄ HIỂU)     -->
                    <!-- (NẾU KHÔNG MUỐN HIỂN THỊ: COMMENT TOÀN BỘ KHỐI <el-tab-pane> NÀY) -->
                    <!-- ================================================================= -->
                    <el-tab-pane name="drawings" lazy>
                        <template #label>
                            <span>
                                <i class="bi bi-diagram-3 me-1"></i> Đối Chiếu Theo Bản Vẽ<span
                                    v-if="currentDetail.detail_available"> ({{ drawingGroupCount }} bản vẽ)</span>
                            </span>
                        </template>
                        <div v-if="!currentDetail.groups || currentDetail.groups.length === 0"
                            class="p-4 text-center text-muted">
                            Không có nhóm bản vẽ nào trong bảng kết quả.
                        </div>
                        <el-collapse v-else v-model="activeCollapseDrawings">
                            <el-collapse-item v-for="(g, idx) in currentDetail.groups" :key="idx" :name="String(idx)">
                                <template #title>
                                    <div class="collapse-title-row">
                                        <b v-if="g.group_kind === 'bbgn'">Đối soát BBGN</b>
                                        <b v-else-if="g.group_kind === 'general'">Lỗi chung (chưa gắn bản vẽ)</b>
                                        <b v-else>Bản vẽ: {{ g.drawing_no }}</b>
                                        <span class="text-muted ms-3">({{ g.total_items }} vật tư)</span>
                                        <el-tag v-if="g.error_count > 0" type="danger" size="mini" class="ms-2">
                                            {{ g.error_count }} lỗi
                                        </el-tag>
                                        <el-tag v-else type="success" size="mini" class="ms-2">Khớp 100%</el-tag>
                                    </div>
                                </template>
                                <el-table :data="g.rows || g.items || []" border size="small"
                                    max-height="clamp(190px, 37vh, 360px)" style="width: 100%">
                                    <el-table-column prop="code" label="Mã vật tư" width="128" align="center">
                                        <template #default="{ row }"><b class="font-mono">{{ row.code }}</b></template>
                                    </el-table-column>
                                    <el-table-column prop="name" label="Tên vật tư" min-width="145"
                                        show-overflow-tooltip />
                                    <el-table-column prop="unit" label="ĐVT" width="56" align="center" />
                                    <el-table-column prop="vendor_qty" :label="g.group_kind === 'bbgn' ? 'KL cần mang' : 'KL thanh toán'" width="104"
                                        align="center" />
                                    <el-table-column prop="qty" :label="g.group_kind === 'bbgn' ? 'KL thực tế' : 'SL Bản vẽ (AI)'" width="104" align="center">
                                        <template #default="{ row }"><b class="text-primary">{{ row.qty
                                                }}</b></template>
                                    </el-table-column>
                                    <el-table-column prop="why" label="Kết quả đối chiếu" min-width="200"
                                        class-name="detail-note-cell">
                                        <template #default="{ row }">
                                            <span :class="row.ok ? 'text-success' : 'text-danger'">{{ row.why }}</span>
                                        </template>
                                    </el-table-column>
                                </el-table>
                            </el-collapse-item>
                        </el-collapse>
                    </el-tab-pane>
                    <!-- ================================================================= -->
                    <!-- KẾT THÚC KHỐI TAB 2: ĐỐI CHIẾU THEO BẢN VẼ                         -->
                    <!-- ================================================================= -->

                    <!-- TAB 3: SOI BẢN VẼ / ẢNH TRÍCH XUẤT -->
                    <el-tab-pane name="images" lazy>
                        <template #label>
                            <span><i class="bi bi-images me-1"></i> Soi Bản Vẽ / Ảnh Trích Xuất ({{
                                currentDetail.images?.length || 0 }})</span>
                        </template>
                        <div v-if="!currentDetail.images || currentDetail.images.length === 0"
                            class="p-4 text-center text-muted">
                            <i class="bi bi-image" style="font-size: 36px;"></i>
                            <p style="margin-top: 10px;">Chưa có ảnh bản vẽ nào được lưu trong phiên này (Hệ thống lưu
                                trữ ảnh sau khi Worker AI render).</p>
                        </div>
                        <div v-else class="images-strip">
                            <div v-for="(img, idx) in currentDetail.images" :key="idx" class="img-thumb-box">
                                <el-image :src="getImgUrl(img.url)" :preview-src-list="previewImageList"
                                    :initial-index="idx" :preview-teleported="true" :hide-on-click-modal="true"
                                    fit="contain" loading="lazy" class="thumb-img" />
                                <div class="thumb-title">{{ img.title || img.name }}</div>
                            </div>
                        </div>
                    </el-tab-pane>

                    <!-- TAB 4: NHẬT KÝ XỬ LÝ (PIPELINE LOGS) -->
                    <el-tab-pane name="logs" lazy>
                        <template #label>
                            <span><i class="bi bi-terminal me-1"></i> Nhật Ký AI</span>
                        </template>
                        <div class="log-console">
                            <div v-for="(l, idx) in currentDetail.logs" :key="idx" class="log-line">
                                <span class="log-index">[{{ idx + 1 }}]</span> {{ l }}
                            </div>
                        </div>
                    </el-tab-pane>
                </el-tabs>
            </div>

            <div v-else class="detail-loading-box">
                <i class="bi bi-exclamation-circle text-warning" style="font-size: 36px;"></i>
                <p class="loading-desc">Chưa có dữ liệu chi tiết cho hồ sơ này.</p>
            </div>

            <template #footer>
                <div class="detail-footer-actions">
                    <template v-if="!detailLoading && currentDetail">
                        <el-upload :show-file-list="false" :auto-upload="false" accept=".xlsx,.xlsm"
                            :on-change="(file) => handleUploadExcel(file, currentTask)"
                            :disabled="!canUpload || currentTask?.STATUS === 'RUNNING'" style="display: inline-block;">
                            <el-button :size="buttonSize" class="btn-upload-file"
                                :loading="currentTask?.STATUS === 'RUNNING'"
                                :disabled="!canUpload || currentTask?.STATUS === 'RUNNING'"
                                :title="!canUpload ? 'Bạn không có quyền tải file lên' : ''">
                                <i v-if="currentTask?.STATUS !== 'RUNNING'" class="bi bi-cloud-arrow-up me-1"></i>
                                {{ currentTask?.STATUS === 'RUNNING' ? 'Đang chạy...' : 'Upload File Excel' }}
                            </el-button>
                        </el-upload>

                        <el-button v-if="currentTask?.RESULT_LINK" :size="buttonSize" type="primary" plain
                            @click="handleDownloadFile(currentTask)">
                            <i class="bi bi-cloud-arrow-down me-1"></i> Tải Báo Cáo
                        </el-button>

                        <el-button :size="buttonSize" class="btn-rerun"
                            :loading="isRerunning || currentTask?.STATUS === 'RUNNING'"
                            :disabled="!canUpload || isRerunning || currentTask?.STATUS === 'RUNNING'"
                            :title="!canUpload ? 'Bạn không có quyền chạy lại AI' : ''"
                            @click="handleRerun(currentTask)">
                            <i class="bi bi-arrow-clockwise me-1"></i> Chạy Lại AI
                        </el-button>
                    </template>
                    <el-button :size="buttonSize" @click="handleCloseDetailDialog">Đóng</el-button>
                </div>
            </template>
        </el-dialog>
    </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch, getCurrentInstance } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { get_total_row, get_data_page, save_mep_rows, delete_mep_rows, get_kpi_summary } from '../js/mepPayment'

// Địa chỉ Worker API & Kích thước nút bấm (Tự động nhận diện Localhost vs Server Production/K8s)
const getFastApiBaseUrl = () => {
    if (typeof window !== 'undefined' && window.__FASTAPI_BASE_URL__) {
        return window.__FASTAPI_BASE_URL__
    }
    if (typeof process !== 'undefined' && process.env && process.env.VITE_FASTAPI_BASE_URL) {
        return process.env.VITE_FASTAPI_BASE_URL
    }
    if (typeof window !== 'undefined' && window.location) {
        const host = window.location.hostname
        if (host === 'localhost' || host === '127.0.0.1') {
            return 'http://127.0.0.1:8000'
        }
        // Khi chạy trên Server nội bộ / K8s: mặc định trỏ theo hostname của server cổng 8000
        // return `${window.location.protocol}//${host}:8000`
        // return 'http://107.126.11.129:30012'
        return '/mep_payment'
    }
    return 'http://127.0.0.1:8000'
}
const FASTAPI_BASE_URL = getFastApiBaseUrl()
const buttonSize = ref('default')
const MAX_UPLOAD_SIZE_MB = 100 // Giới hạn file Excel upload tối đa 100MB

// ====================================================================
// THÔNG TIN TÀI KHOẢN ĐĂNG NHẬP ONEAI (THEO CHUẨN authStore / knoxId)
// ====================================================================
const _userInfo = ref(null)

const getUserInfo = () => {
    try {
        // 1. Lấy từ Vuex Store của OneAI qua component instance ($store.getters['authStore/userInfo'])
        const vm = getCurrentInstance()
        const appStore = vm?.appContext?.config?.globalProperties?.$store || vm?.proxy?.$store
        if (appStore?.getters && appStore.getters['authStore/userInfo']) {
            return appStore.getters['authStore/userInfo']
        }
    } catch (e) { }

    try {
        // 2. Lấy từ biến window.store toàn cục nếu nền tảng OneAI đưa ra window
        if (typeof window !== 'undefined' && window.store?.getters && window.store.getters['authStore/userInfo']) {
            return window.store.getters['authStore/userInfo']
        }
    } catch (e) { }

    try {
        // 3. Fallback: Lấy từ LocalStorage session của OneAI
        const cached = localStorage.getItem('userInfo') || localStorage.getItem('user')
        if (cached) {
            return JSON.parse(cached)
        }
    } catch (e) { }

    return null
}

// Knox ID & Tên người dùng OneAI (Tách bạch giữa hiển thị UI và lưu Database)
// 1. Tên hiển thị thân thiện trên UI (Ví dụ: "Nguyễn Văn Hùng")
const loginUserName = computed(() => {
    return _userInfo.value?.name || _userInfo.value?.knoxId || ''
})

// 2. Mã Knox ID dùng để lưu vào cột REVIEW_BY trong Database (Ví dụ: "vhung99.nguyen")
const loginKnoxId = computed(() => {
    return _userInfo.value?.knoxId || _userInfo.value?.userId || _userInfo.value?.userName || _userInfo.value?.name || ''
})

// 3. Chuỗi hiển thị đầy đủ kết hợp cả Tên và Knox ID (Ví dụ: "Nguyễn Văn Hùng (vhung99.nguyen)")
const loginUserDisplay = computed(() => {
    const name = _userInfo.value?.name
    const knox = _userInfo.value?.knoxId
    if (name && knox && name !== knox) {
        return `${name} (${knox})`
    }
    return name || knox || ''
})

// Giữ lại loginUser tương thích cho các nhãn UI
const loginUser = loginUserName

// ====================================================================
// QUẢN LÝ PHÂN QUYỀN ADMIN VÀ USER
// ====================================================================
const userPermissions = ref({
    is_admin: false,
    can_edit: true,
    can_delete: false,
    can_upload: true
})

const canEdit = computed(() => !!userPermissions.value.can_edit)
const canDelete = computed(() => !!userPermissions.value.can_delete)
const canUpload = computed(() => !!userPermissions.value.can_upload)
const isAdmin = computed(() => !!userPermissions.value.is_admin)

const userRoles = computed(() => {
    const r = _userInfo.value?.roles || _userInfo.value?.role || []
    if (Array.isArray(r)) return r
    if (typeof r === 'string') return r.split(',').map(s => s.trim()).filter(Boolean)
    return []
})

const loadUserPermissions = async () => {
    try {
        const knox = loginKnoxId.value || ''
        const roles = userRoles.value || []
        const res = await axios.get(`${FASTAPI_BASE_URL}/mep_payment/permissions`, {
            params: {
                user_id: knox,
                roles: roles.join(',')
            }
        })
        if (res.data?.status === 'ok' && res.data?.data) {
            userPermissions.value = res.data.data
            console.log('🔒 [Auth Permissions loaded]:', userPermissions.value)
        }
    } catch (err) {
        console.warn('⚠️ [Permissions Error] Không thể tải phân quyền từ server:', err)
    }
}

// Bộ lọc (Tháng kiểm tra & Trạng thái & Từ khóa tìm kiếm đa năng)
const selectedStatus = ref('')
const selectedMonth = ref('')
const searchKeyword = ref('')
const SEARCH_DELAY_MS = 300
let appliedSearchKeyword = 'ALL'
let searchRevision = 0
let searchTimer
let isSearchComposing = false
const statusOptions = [
    { label: 'Tất cả trạng thái', value: 'ALL' },
    { label: 'Chờ duyệt / Mới', value: 'WAITING' },
    { label: 'Đang xử lý', value: 'RUNNING' },
    { label: 'Hoàn tất', value: 'COMPLETED' },
    { label: 'Đã dừng AI', value: 'STOPPED' },
    { label: 'Thất bại', value: 'CANCEL' }
]
const activeKpiFilter = ref('ALL')

// DANH MỤC PHÂN CẤP CỦA GROUP VÀ PART (CASCADING DROPDOWN)
const groupOptions = [
    { label: 'ESH', value: 'ESH Group' },
    { label: 'Electricity Technology', value: 'Electricity Technology Group' },
    { label: 'Infra', value: 'Infra Group' }

]

const partMapping = {
    'ESH Group': [
        { label: 'Disaster Prevention', value: 'Disaster Prevention' },
        { label: 'Enviroment', value: 'Enviroment' },
        { label: 'Health', value: 'Health' },
        { label: 'Safety', value: 'Safety' }
    ],
    'Electricity Technology Group': [
        { label: 'Electricity Construction', value: 'Electricity Construction' },
        { label: 'Electricity Operation', value: 'Electricity Operation' },
        { label: 'Electricity Technology', value: 'Electricity Technology' }
    ],
    'Infra Group': [
        { label: 'Clean Room Technology', value: 'Clean Room Technology' },
        { label: 'Construction', value: 'Construction' },
        { label: 'Infra Operation', value: 'Infra Operation' },
        { label: 'Infra Technology', value: 'Infra Technology' },
        { label: 'IRP', value: 'IRP' }
    ]

}

const defaultParts = [
    { label: 'Disaster Prevention', value: 'Disaster Prevention' },
    { label: 'Enviroment', value: 'Enviroment' },
    { label: 'Health', value: 'Health' },
    { label: 'Safety', value: 'Safety' },
    { label: 'Electricity Construction', value: 'Electricity Construction' },
    { label: 'Electricity Operation', value: 'Electricity Operation' },
    { label: 'Electricity Technology', value: 'Electricity Technology' },
    { label: 'Clean Room Technology', value: 'Clean Room Technology' },
    { label: 'Construction', value: 'Construction' },
    { label: 'Infra Operation', value: 'Infra Operation' },
    { label: 'Infra Technology', value: 'Infra Technology' },
    { label: 'IRP', value: 'IRP' },
    { label: 'Infra QA ', value: 'Infra QA ' },
    { label: 'V4 Project', value: 'V4 Project' }
]

const getPartsByGroup = (groupName) => {
    if (!groupName) return defaultParts
    const key = String(groupName).trim()
    if (partMapping[key]) return partMapping[key]
    if (partMapping[`${key} Group`]) return partMapping[`${key} Group`]
    const withoutGroup = key.replace(/ Group$/i, '')
    if (partMapping[withoutGroup]) return partMapping[withoutGroup]
    return defaultParts
}

const onGroupChange = (row) => {
    if (!row) return
    const validParts = getPartsByGroup(row.GROUP_NAME).map(p => p.value)
    // Nếu Part hiện tại không nằm trong danh sách của Group mới -> Tự động reset
    if (row.PART_NAME && !validParts.includes(row.PART_NAME)) {
        row.PART_NAME = ''
    }
}

// Bảng dữ liệu & Phân trang
const tableRef = ref(null)
const tableViewport = ref(null)
const tableWidth = ref(0)
const fixedLeft = computed(() => tableWidth.value >= 740 ? 'left' : false)
const fixedRight = computed(() => tableWidth.value >= 1250 ? 'right' : false)
const compactPagination = computed(() => tableWidth.value < 640)
let tableResizeObserver
const tableData = ref([])
const editableFields = ['KEYID', 'TASK_NAME', 'PAYMENT_MONTH', 'PIC', 'GROUP_NAME', 'PART_NAME']
const originalValues = new WeakMap()
const hasDrafts = computed(() => tableData.value.some(row => row.isNew || row.isEditing))

const beginEdit = (row) => {
    if (isSaving.value) return
    if (!row.isNew && !originalValues.has(row)) {
        originalValues.set(row, Object.fromEntries(editableFields.map(field => [field, row[field]])))
        row.old_keyid = row.KEYID
    }
    row.isEditing = true
}

// Bắt đầu sửa Số WO trực tiếp trên ô bảng (Mục 1)
const handleKeyidFocus = (row) => {
    if (!row.old_keyid && !row.isNew) {
        row.old_keyid = row.KEYID
    }
}

const handleRowDoubleClick = (row) => {
    if (!canEdit.value) {
        ElMessage.warning('Bạn không có quyền chỉnh sửa dữ liệu.')
        return
    }
    beginEdit(row)
}

const handleMonthDoubleClick = (row) => {
    if (!canEdit.value) {
        ElMessage.warning('Bạn không có quyền chỉnh sửa dữ liệu.')
        return
    }
    if (row.STATUS === 'RUNNING') {
        ElMessage.warning('Không thể đổi tháng khi AI đang chạy!')
        return
    }
    beginEdit(row)
}

const startEditKeyid = (row) => {
    if (!canEdit.value) {
        ElMessage.warning('Bạn không có quyền chỉnh sửa số WO.')
        return
    }
    if (row.STATUS === 'RUNNING') {
        ElMessage.warning("Hồ sơ đang trong quá trình AI đối soát, không thể sửa số WO!")
        return
    }
    if (!row.old_keyid && !row.isNew) {
        row.old_keyid = row.KEYID
    }
    beginEdit(row)
}
const selectedRows = ref([])
const pendingUploads = ref(new Set())
const isStoppingAI = ref(false)
const isStopping = row => row?.STATUS === 'RUNNING' && String(row.REASON || '').startsWith('Đang dừng AI')
const selectedJobToStop = computed(() => {
    const [row] = selectedRows.value
    if (selectedRows.value.length !== 1 || !row?.KEYID || row.STATUS !== 'RUNNING' ||
        isStopping(row) || pendingUploads.value.has(row.KEYID)) return null
    const account = String(loginKnoxId.value || '').trim().toLowerCase()
    const pic = String(row.PIC || '').trim().toLowerCase()
    const displayName = String(loginUserDisplay.value || loginUserName.value || '').trim().toLowerCase()
    return isAdmin.value || (account && (pic === account || pic === displayName)) ? row : null
})
const page = ref(1)
const pageSize = ref(20)
const total = ref(0)
const isSaving = ref(false)
const isLoading = ref(false)

// State cho Dialog Chi tiết đối soát & Rerun
const showDetailDialog = ref(false)
const detailLoading = ref(false)
const currentTask = ref(null)
const currentDetail = ref(null)
const activeDetailTab = ref('errors')
const activeCollapseDrawings = ref(['0'])
const detailReviewNote = ref('')
const isRerunning = ref(false)

// Biến Smart Polling (Thăm dò thông minh tự động bật/tắt)
let smartPollTimer = null
let smartPollCount = 0

const stopSmartPolling = () => {
    if (smartPollTimer) {
        clearInterval(smartPollTimer)
        smartPollTimer = null
        smartPollCount = 0
    }
}

const startSmartPollingIfNeeded = () => {
    const hasRunning = tableData.value.some(r => r.STATUS === 'RUNNING')
    if (!hasRunning) {
        stopSmartPolling()
        return
    }

    if (smartPollTimer) return // Đã bật rồi thì không tạo thêm interval trùng lặp

    smartPollCount = 0
    console.log("⚡ [Smart Polling] Kích hoạt thăm dò tiến độ mỗi 3 giây...")

    smartPollTimer = setInterval(async () => {
        smartPollCount++

        // Nếu người dùng đang thêm dòng mới (isNew), tạm ngưng không đè dữ liệu
        if (hasDrafts.value) return

        const revision = searchRevision
        try {
            const data = await get_data_page(
                page.value, pageSize.value,
                selectedStatus.value || 'ALL',
                selectedMonth.value || 'ALL',
                appliedSearchKeyword
            )
            if (revision !== searchRevision || hasDrafts.value) return
            if (Array.isArray(data)) {
                let processed = data
                if (selectedStatus.value === 'OK') {
                    processed = processed.filter(r => r.STATUS === 'COMPLETED' && (Number(r.ERROR_COUNT) === 0 || !r.ERROR_COUNT))
                } else if (selectedStatus.value === 'ERR') {
                    processed = processed.filter(r => r.STATUS === 'COMPLETED' && Number(r.ERROR_COUNT) > 0)
                }

                const currentRows = tableData.value
                const sameRows = processed.length === currentRows.length &&
                    processed.every((row, index) => row.KEYID === currentRows[index].KEYID)
                if (sameRows) {
                    // Giữ lựa chọn checkbox khi chỉ cập nhật tiến độ của các dòng hiện tại.
                    processed.forEach((row, index) => Object.assign(currentRows[index], row))
                } else {
                    tableData.value = processed.map(row => ({ ...row, isNew: false, isEditing: false }))
                }
                if (showDetailDialog.value && currentTask.value) {
                    const updatedCurrent = data.find(r => r.KEYID === currentTask.value.KEYID)
                    if (updatedCurrent) {
                        Object.assign(currentTask.value, updatedCurrent)
                    }
                }
            }

            // Cứ mỗi 2 nhịp polling (6 giây), tự động đồng bộ lại 5 thẻ KPI
            if (smartPollCount % 2 === 0) {
                loadKpiSummary()
            }

            // Khi không còn dòng nào RUNNING nữa -> Dừng polling ngay lập tức và làm mới KPI + total
            const stillRunning = tableData.value.some(r => r.STATUS === 'RUNNING')
            if (!stillRunning) {
                console.log("🎉 [Smart Polling] Tất cả tác vụ AI đã hoàn tất. Tắt polling.")
                stopSmartPolling()
                loadTotal()
                loadKpiSummary()
            }
        } catch (err) {
            console.error("[Smart Polling Error]", err)
        }
    }, 3000)
}

// 1. TẢI DỮ LIỆU TỪ BACKEND
const loadData = async () => {
    if (hasDrafts.value) return
    const revision = searchRevision
    try {
        const data = await get_data_page(
            page.value, pageSize.value,
            selectedStatus.value || 'ALL',
            selectedMonth.value || 'ALL',
            appliedSearchKeyword
        )
        if (revision !== searchRevision || hasDrafts.value) return
        let processed = data || []

        // Client-side fallback bảo vệ 2 lớp: Nếu backend cũ trả về tất cả COMPLETED khi filter OK/ERR
        if (selectedStatus.value === 'OK') {
            processed = processed.filter(r => r.STATUS === 'COMPLETED' && (Number(r.ERROR_COUNT) === 0 || !r.ERROR_COUNT))
        } else if (selectedStatus.value === 'ERR') {
            processed = processed.filter(r => r.STATUS === 'COMPLETED' && Number(r.ERROR_COUNT) > 0)
        }

        tableData.value = processed.map(row => ({
            ...row,
            isNew: false,
            isEditing: false
        }))
        startSmartPollingIfNeeded()
    } catch (err) {
        console.error("Lỗi tải bảng dữ liệu MEP:", err)
    }
}

const loadTotal = async () => {
    const revision = searchRevision
    try {
        const res = await get_total_row(
            selectedStatus.value || 'ALL',
            selectedMonth.value || 'ALL',
            appliedSearchKeyword
        )
        if (revision !== searchRevision) return
        total.value = res?.[0]?.TOTAL ?? 0
    } catch (err) {
        console.error("Lỗi lấy tổng số dòng:", err)
    }
}

// 2. 5 CHỈ SỐ KPI TOÀN CỤC CỐ ĐỊNH (KHÔNG BỊ THAY ĐỔI THEO PHÂN TRANG HAY KHI BẤM LỌC)
const kpiStats = ref({
    total: 0,
    ok: 0,
    err: 0,
    running: 0,
    waiting: 0
})

const loadKpiSummary = async () => {
    const revision = searchRevision
    try {
        if (typeof get_kpi_summary === 'function') {
            const res = await get_kpi_summary(
                selectedMonth.value || 'ALL',
                appliedSearchKeyword
            )
            if (revision !== searchRevision) return
            if (res && res[0]) {
                kpiStats.value = {
                    total: Number(res[0].TOTAL ?? 0),
                    ok: Number(res[0].OK_COUNT ?? 0),
                    err: Number(res[0].ERR_COUNT ?? 0),
                    running: Number(res[0].RUNNING_COUNT ?? 0),
                    waiting: Number(res[0].WAITING_COUNT ?? 0)
                }
                return
            }
        }
    } catch (err) {
        console.warn("⚠️ [Gateway get_kpi_summary] Chưa cấu hình trên Gateway, dùng kênh FastAPI Worker...")
    }

    // Kênh dự phòng 2: FastAPI Worker (:8000)
    if (revision !== searchRevision) return
    try {
        const resFast = await axios.get(`${FASTAPI_BASE_URL}/mep_payment/kpi_summary`, {
            params: {
                payment_month: selectedMonth.value || 'ALL',
                keyword: appliedSearchKeyword
            }
        })
        if (revision !== searchRevision) return
        if (resFast.data?.data) {
            kpiStats.value = resFast.data.data
            return
        }
    } catch (fastErr) {
        console.warn("⚠️ [FastAPI kpi_summary Warning]", fastErr)
    }
}

const handleReload = async () => {
    if (hasDrafts.value) return
    const revision = searchRevision
    isLoading.value = true
    try {
        await Promise.all([loadKpiSummary(), loadTotal(), loadData()])
    } finally {
        if (revision === searchRevision) isLoading.value = false
    }
}

const submitSearch = (event) => {
    if (hasDrafts.value || isSearchComposing || event?.isComposing || event?.keyCode === 229) return
    clearTimeout(searchTimer)
    const keyword = searchKeyword.value.trim() || 'ALL'
    if (keyword !== appliedSearchKeyword) {
        appliedSearchKeyword = keyword
        searchRevision++
        page.value = 1
    }
    return handleReload()
}

const scheduleSearch = () => {
    clearTimeout(searchTimer)
    const keyword = searchKeyword.value.trim() || 'ALL'
    if (!hasDrafts.value && !isSearchComposing && keyword !== appliedSearchKeyword) {
        searchTimer = setTimeout(submitSearch, SEARCH_DELAY_MS)
    }
}

const beginSearchComposition = () => {
    isSearchComposing = true
    clearTimeout(searchTimer)
}

const endSearchComposition = () => {
    isSearchComposing = false
    scheduleSearch()
}

const handleKpiFilter = (statusKey) => {
    if (hasDrafts.value) return
    activeKpiFilter.value = statusKey
    if (statusKey === 'ALL') {
        selectedStatus.value = ''
    } else {
        selectedStatus.value = statusKey
    }
    loadKpiSummary()
}

// 3. DIALOG CHI TIẾT ĐỐI SOÁT (OPEN DETAIL MODAL)
const handleCloseDetailDialog = (done) => {
    showDetailDialog.value = false
    if (typeof done === 'function') {
        done()
    }
}

const openDetailModal = async (row) => {
    if (!row || !row.KEYID) return
    currentTask.value = row
    detailReviewNote.value = row.REVIEW_NOTE || ''
    showDetailDialog.value = true
    detailLoading.value = true
    activeDetailTab.value = 'errors'
    activeCollapseDrawings.value = ['0']

    try {
        const res = await axios.get(`${FASTAPI_BASE_URL}/mep_payment/detail/${encodeURIComponent(row.KEYID)}`, {
            params: {
                status: row.STATUS || 'COMPLETED',
                error_count: row.ERROR_COUNT || 0,
                reason: row.REASON || '',
                month: row.PAYMENT_MONTH || ''
            }
        })
        const data = res.data || {}
        currentDetail.value = {
            keyid: data.keyid || row.KEYID,
            detail_available: data.detail_available !== false,
            mode: data.mode || 'MEP AI Vision (Qwen)',
            error_count: Number(data.error_count ?? row.ERROR_COUNT ?? 0),
            error_types: (data.error_types && typeof data.error_types === 'object') ? data.error_types : {},
            drawings_count: Number(data.drawings_count ?? 1),
            total_items: Number(data.total_items ?? 0),
            matched_items: Number(data.matched_items ?? (Math.max(0, Number(data.total_items ?? 0) - Number(data.error_count ?? row.ERROR_COUNT ?? 0)))),
            total_codes: data.total_codes == null ? null : Number(data.total_codes),
            matched_codes: data.matched_codes == null ? null : Number(data.matched_codes),
            match_rate: data.match_rate || '',
            sheet: data.sheet || '1. Đối Soát Bản Vẽ',
            errors: Array.isArray(data.errors) ? data.errors : [],
            groups: Array.isArray(data.groups)
            ? [...data.groups].sort((a, b) => Number(b.error_count > 0) - Number(a.error_count > 0)): [],
            images: Array.isArray(data.images) ? data.images : [],
            logs: Array.isArray(data.logs) ? data.logs : []
        }
        // Tự động đồng bộ số lỗi chi tiết vào dòng hiện tại trên bảng
        if (currentDetail.value && currentDetail.value.error_count !== undefined) {
            row.ERROR_COUNT = currentDetail.value.error_count
        }
    } catch (err) {
        console.warn("Không thể tải chi tiết từ API Worker:", err)
        currentDetail.value = {
            keyid: row.KEYID,
            detail_available: false,
            mode: 'MEP AI Vision (Qwen)',
            error_count: Number(row.ERROR_COUNT || 0),
            error_types: {},
            errors: [],
            groups: [],
            images: [],
            logs: [
                `Hồ sơ: ${row.KEYID}`,
                `Trạng thái: ${row.STATUS}`,
                `Ghi chú: ${row.REASON || 'Chưa có nhật ký'}`
            ]
        }
    } finally {
        detailLoading.value = false
    }
}

const drawingGroupCount = computed(() =>
    (currentDetail.value?.groups ?? []).filter(group => !group.group_kind || group.group_kind === 'drawing').length
)

const errorTypeEntries = computed(() => {
    const et = currentDetail.value?.error_types
    if (!et) return []
    if (Array.isArray(et)) {
        return et.map(item => [String(item), 1])
    }
    if (typeof et === 'object') {
        return Object.entries(et)
    }
    return []
})

// Tỷ lệ chuẩn xác (% Khớp) của toàn bộ hồ sơ nghiệm thu
const matchRate = computed(() => {
    const detail = currentDetail.value
    const hasCodeTotals = detail?.total_codes != null && detail?.matched_codes != null
    const total = hasCodeTotals ? detail.total_codes : Number(detail?.total_items || 0)
    if (total <= 0) {
        return {
            percent: 100,
            text: '100%',
            countText: '0/0',
            description: 'Chưa có mã SDAC để tính tỷ lệ',
            isOk: true,
            isWarn: false,
            isErr: false
        }
    }
    const matched = hasCodeTotals ? detail.matched_codes : Number(detail?.matched_items || 0)
    const pct = Math.max(0, Math.min(100, Math.round((matched / total) * 1000) / 10))
    const isOk = pct >= 100
    const isWarn = pct >= 80 && pct < 100
    const isErr = pct < 80

    return {
        percent: pct,
        text: `${pct}%`,
        countText: `${matched}/${total}`,
        description: `Khớp ${matched}/${total} ${hasCodeTotals ? 'mã SDAC' : 'dòng vật tư'}`,
        isOk,
        isWarn,
        isErr
    }
})

const getImgUrl = (url) => {
    if (!url) return ''
    return url.startsWith('http') ? url : `${FASTAPI_BASE_URL}${url}`
}

const previewImageList = computed(() => {
    const imgs = currentDetail.value?.images
    if (!imgs || !Array.isArray(imgs)) return []
    return imgs.filter(img => img && img.url).map(img => getImgUrl(img.url))
})

const submitDetailReview = async (decision) => {
    if (!currentTask.value) return
    await handleReview(currentTask.value, decision, detailReviewNote.value)
    currentTask.value.REVIEW_NOTE = detailReviewNote.value
}

// 4. CHẠY LẠI AI (RERUN AI TASK)
const handleRerun = async (row) => {
    if (!row || !row.KEYID) return
    if (!canUpload.value) {
        ElMessage.warning('Bạn không có quyền chạy lại AI đối soát.')
        return
    }
    if (row.STATUS === 'RUNNING') {
        ElMessage.warning("Hồ sơ đang trong quá trình xử lý AI, vui lòng đợi hoàn tất!")
        return
    }

    isRerunning.value = true
    const uploader = loginUserDisplay.value || loginUserName.value || 'Kỹ sư MEP'
    try {
        const res = await axios.post(`${FASTAPI_BASE_URL}/mep_payment/rerun/${encodeURIComponent(row.KEYID)}`, null, {
            params: {
                uploader_name: uploader,
                user_id: loginKnoxId.value || '',
                roles: (userRoles.value || []).join(',')
            }
        })
        row.PIC = uploader
        row.STATUS = 'RUNNING'
        row.PROGRESS = 5
        row.REASON = 'Đang chạy lại AI đối soát...'
        kpiStats.value.running = (kpiStats.value.running || 0) + 1
        ElMessage.success(res.data?.message || "Đã kích hoạt chạy lại AI!")
        startSmartPollingIfNeeded()
        loadKpiSummary()
        if (showDetailDialog.value && currentTask.value?.KEYID === row.KEYID) {
            currentTask.value.PIC = uploader
            currentTask.value.STATUS = 'RUNNING'
        }
    } catch (err) {
        console.error("Lỗi rerun task:", err)
        ElMessage.error(err.response?.data?.detail || err.message || "Không thể chạy lại AI. Vui lòng bấm Upload lại file Excel!")
    } finally {
        isRerunning.value = false
    }
}

// 5. CHỌN DÒNG TRONG BẢNG (SELECTION)
const handleSelectionChange = (selection) => {
    selectedRows.value = selection
}

// 6. THAO TÁC INSERT (THÊM DÒNG MỚI VÀO CUỐI BẢNG)
const handleInsert = () => {
    if (isSaving.value) return
    if (!canEdit.value) {
        ElMessage.warning('Bạn không có quyền thêm dòng mới.')
        return
    }

    const currentMaxStt = tableData.value.reduce((max, r) => Math.max(max, Number(r.STT) || 0), 0)
    const nextStt = Math.max(Number(total.value || 0) + 1, currentMaxStt + 1)

    const newRow = {
        STT: nextStt,
        KEYID: '',
        TASK_NAME: '',
        PAYMENT_MONTH: selectedMonth.value || new Date().toISOString().slice(0, 7),
        PIC: loginUser.value || '',
        GROUP_NAME: '',
        PART_NAME: '',
        STATUS: 'WAITING',
        ERROR_COUNT: 0,
        isNew: true,
        isEditing: true
    }
    tableData.value.push(newRow)
    total.value = Math.max(Number(total.value || 0) + 1, nextStt)
    ElMessage.info(`Đã thêm 1 dòng mới (STT #${nextStt}) vào cuối bảng. Vui lòng nhập thông tin và bấm [Save].`)
}

// 7. THAO TÁC SAVE (LƯU CÁC DÒNG MỚI HOẶC SỬA XUỐNG DB)
const cancelEdits = async () => {
    if (isSaving.value || !hasDrafts.value) return
    const rows = tableData.value.filter(row => row.isNew || row.isEditing)
    const changed = rows.some(row => {
        const original = originalValues.get(row)
        return row.isNew ? Boolean(row.KEYID || row.TASK_NAME)
            : original && editableFields.some(field => row[field] !== original[field])
    })
    if (changed) {
        try {
            await ElMessageBox.confirm('Bỏ các chỉnh sửa chưa lưu trên trang này?', 'Hủy chỉnh sửa', {
                confirmButtonText: 'Bỏ chỉnh sửa', cancelButtonText: 'Tiếp tục sửa', type: 'warning'
            })
        } catch {
            return
        }
    }
    for (const row of rows) {
        const original = originalValues.get(row)
        if (original) Object.assign(row, original)
        originalValues.delete(row)
        delete row.old_keyid
        row.isEditing = false
    }
    for (const row of selectedRows.value.filter(row => row.isNew)) {
        tableRef.value?.toggleRowSelection(row, false)
    }
    tableData.value = tableData.value.filter(row => !row.isNew)
}
const handleSave = async () => {
    if (isSaving.value) return
    if (!canEdit.value) {
        ElMessage.error('Bạn không có quyền lưu chỉnh sửa.')
        return
    }

    const modifiedRows = tableData.value.filter(r => r.isNew || r.isEditing)
    if (modifiedRows.length === 0) {
        ElMessage.info("Không có dòng nào thay đổi để lưu.")
        return
    }

    // Kiểm tra không để trống KEYID
    for (const r of modifiedRows) {
        if (!r.KEYID || !String(r.KEYID).trim()) {
            ElMessage.warning("Vui lòng nhập Số Công Việc (KEYID) trước khi lưu!")
            return
        }
    }

    // Kiểm tra trùng lặp Số Công Việc (KEYID)
    for (const r of modifiedRows) {
        if (r.isNew) {
            const isDuplicate = tableData.value.some(
                item => item !== r && String(item.KEYID).trim().toUpperCase() === String(r.KEYID).trim().toUpperCase()
            )
            if (isDuplicate) {
                ElMessage.error(`Số công việc (KEYID) "${r.KEYID}" đã tồn tại! Vui lòng nhập mã khác.`)
                return
            }
        } else if (r.old_keyid && String(r.old_keyid).trim().toUpperCase() !== String(r.KEYID).trim().toUpperCase()) {
            const isDuplicate = tableData.value.some(
                item => item !== r && String(item.KEYID).trim().toUpperCase() === String(r.KEYID).trim().toUpperCase()
            )
            if (isDuplicate) {
                ElMessage.error(`Số công việc mới "${r.KEYID}" trùng với dòng khác trong bảng! Vui lòng nhập mã khác.`)
                return
            }
        }
    }

    isSaving.value = true
    try {
        const payload = {
            user_id: loginKnoxId.value || '',
            roles: userRoles.value || [],
            rows: modifiedRows.map(r => ({
                KEYID: String(r.KEYID).trim(),
                OLD_KEYID: (r.old_keyid && String(r.old_keyid).trim() !== String(r.KEYID).trim()) ? String(r.old_keyid).trim() : undefined,
                TASK_NAME: String(r.TASK_NAME || '').trim(),
                PAYMENT_MONTH: String(r.PAYMENT_MONTH || '').trim(),
                PIC: String(r.PIC || '').trim(),
                PART_NAME: String(r.PART_NAME || '').trim(),
                GROUP_NAME: String(r.GROUP_NAME || '').trim(),
                STATUS: r.STATUS || 'WAITING',
                isNew: !!r.isNew
            }))
        }
        const res = await axios.post(`${FASTAPI_BASE_URL}/mep_payment/save_rows`, payload)
        for (const row of modifiedRows) {
            row.isNew = false
            row.isEditing = false
            delete row.old_keyid
            originalValues.delete(row)
        }
        ElMessage.success(res.data?.message || "Lưu dữ liệu thành công!")
        await handleReload()
    } catch (err) {
        console.error("Lỗi khi lưu dòng:", err)
        ElMessage.error(err.response?.data?.detail || err.message || "Lỗi khi lưu dữ liệu xuống Database!")
    } finally {
        isSaving.value = false
    }
}

const handleStopAI = async () => {
    const job = selectedJobToStop.value
    if (!job || hasDrafts.value || isStoppingAI.value) return
    isStoppingAI.value = true
    try {
        await axios.post(FASTAPI_BASE_URL + '/mep_payment/stop/' + encodeURIComponent(job.KEYID), {
            user_id: loginKnoxId.value || '',
            roles: userRoles.value || []
        })
        searchRevision++
        job.REASON = 'Đang dừng AI...'
        ElMessage.info('Đã gửi yêu cầu dừng AI.')
        await handleReload()
    } catch (err) {
        ElMessage.error(err.response?.data?.detail || err.message || 'Không thể dừng AI.')
    } finally {
        isStoppingAI.value = false
    }
}

// 8. THAO TÁC DELETE (XÓA CÁC DÒNG ĐƯỢC CHỌN)
const handleDelete = async () => {
    if (hasDrafts.value) {
        ElMessage.warning("Hãy lưu hoặc hủy chỉnh sửa trước khi xóa hồ sơ.")
        return
    }
    if (!canDelete.value) {
        ElMessage.error('Chỉ Admin mới được xóa hồ sơ.')
        return
    }

    const rowsToDelete = [...selectedRows.value]
    if (rowsToDelete.some(row => pendingUploads.value.has(row.KEYID))) return
    if (rowsToDelete.length === 0) {
        ElMessage.warning("Vui lòng chọn ít nhất 1 dòng để xóa.")
        return
    }

    const newRows = rowsToDelete.filter(r => r.isNew)
    const dbKeys = rowsToDelete.filter(r => !r.isNew && r.KEYID).map(r => r.KEYID)
    const hasRunningJobs = rowsToDelete.some(row => row.STATUS === 'RUNNING')
    try {
        await ElMessageBox.confirm(
            hasRunningJobs
                ? `Hồ sơ đang chạy sẽ được dừng trước khi xóa ${rowsToDelete.length} dòng đã chọn.`
                : `Bạn có chắc chắn muốn xóa ${rowsToDelete.length} dòng đã chọn?`,
            hasRunningJobs ? 'Xác nhận dừng và xóa' : 'Xác nhận xóa',
            {
                confirmButtonText: hasRunningJobs ? 'Dừng và xóa' : 'Xác nhận',
                cancelButtonText: 'Hủy',
                type: 'warning',
                customClass: `mep-delete-confirm ${isDarkMode.value ? 'theme-dark' : 'theme-light'}`
            }
        )

        if (newRows.length > 0) {
            tableData.value = tableData.value.filter(r => !newRows.includes(r))
            total.value = Math.max(0, total.value - newRows.length)
        }

        if (dbKeys.length > 0) {
            const res = await axios.post(`${FASTAPI_BASE_URL}/mep_payment/delete_rows`, {
                keyids: dbKeys,
                user_id: loginKnoxId.value || '',
                roles: userRoles.value || []
            })
            searchRevision++
            if (res.data?.status === 'pending') {
                ElMessage.info(res.data.message)
            } else {
                ElMessage.success(res.data?.message || `Đã xóa ${dbKeys.length} dòng thành công!`)
            }
            await handleReload()
        } else {
            ElMessage.success("Đã xóa dòng tạm khỏi bảng.")
        }
    } catch (err) {
        if (err !== 'cancel') {
            console.error("Lỗi xóa dòng:", err)
            ElMessage.error(err.response?.data?.detail || err.message || "Không thể xóa dòng đã chọn!")
        }
    }
}

// 9. THAO TÁC TẢI BÁO CÁO (BLOB DOWNLOAD CHỐNG CHẶN)
const saveReportBlob = (data, filename) => {
    const blobUrl = window.URL.createObjectURL(data)
    const link = document.createElement('a')
    link.href = blobUrl
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.URL.revokeObjectURL(blobUrl)
}

const reportDownloadError = async (err, fallback) => {
    const data = err.response?.data
    if (data instanceof Blob) {
        try {
            return JSON.parse(await data.text()).detail || fallback
        } catch {
            return fallback
        }
    }
    return data?.detail || fallback
}

const responseFilename = (response, fallback) => {
    const disposition = response.headers['content-disposition'] || ''
    const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)
    const quotedName = disposition.match(/filename="?([^";]+)"?/i)
    return encodedName ? decodeURIComponent(encodedName[1]) : quotedName?.[1] || fallback
}

const downloadingInputs = ref(new Set())
const canDownloadInput = (row) => Boolean(row.KEYID && !row.isNew && !row.isEditing &&
    (Number(row.HAS_INPUT_FILE) === 1 || ['RUNNING', 'COMPLETED', 'CANCEL', 'STOPPED'].includes(row.STATUS)))

const handleDownloadInput = async (row) => {
    if (!canDownloadInput(row) || downloadingInputs.value.has(row.KEYID)) return
    const keyid = row.KEYID
    downloadingInputs.value.add(keyid)
    try {
        const url = `${FASTAPI_BASE_URL}/mep_payment/inputs/${encodeURIComponent(keyid)}`
        const res = await axios.get(url, { responseType: 'blob' })
        const extension = /macroenabled/i.test(res.headers['content-type'] || '') ? 'xlsm' : 'xlsx'
        saveReportBlob(res.data, responseFilename(res, `${keyid}.${extension}`))
    } catch (err) {
        ElMessage.error(await reportDownloadError(err, 'Không thể tải file gốc của hồ sơ.'))
    } finally {
        downloadingInputs.value.delete(keyid)
    }
}

const handleDownloadFile = async (row) => {
    if (!row.RESULT_LINK) return

    try {
        // const url = row.RESULT_LINK.startsWith('http')
        //     ? row.RESULT_LINK
        //     : `${FASTAPI_BASE_URL}${row.RESULT_LINK}`
        ElMessage.info("Đang chuẩn bị tải file báo cáo...")
        const url = `${FASTAPI_BASE_URL}/mep_payment/reports/${encodeURIComponent(row.KEYID)}`
        const res = await axios.get(url, { responseType: 'blob' })
        saveReportBlob(res.data, responseFilename(res, `${row.KEYID}.xlsx`))

        ElMessage.success("Tải file thành công!")
    } catch (err) {
        ElMessage.error(await reportDownloadError(err, 'Không thể tải báo cáo Excel.'))
    }
}

const exportStatusLabels = { COMPLETED: 'Hoàn Tất', RUNNING: 'Đang Xử Lý', WAITING: 'Chờ Duyệt', CANCEL: 'Thất Bại', STOPPED: 'Đã dừng AI' }
const exportTaskRow = (row) => {
    const completed = row.STATUS === 'COMPLETED'
    const errors = Number(row.ERROR_COUNT || 0)
    const result = completed ? (errors ? `Lệch ${errors} lỗi` : 'Khớp 100%') :
        row.STATUS === 'RUNNING' ? 'Đang đối soát' : row.STATUS === 'CANCEL' ? 'Lỗi xử lý' : ''
    return {
        stt: row.STT ?? null,
        keyid: row.KEYID,
        task_name: row.TASK_NAME || '',
        payment_month: row.PAYMENT_MONTH || '',
        pic: row.PIC || '',
        group_name: row.GROUP_NAME || '',
        part_name: row.PART_NAME || '',
        status: exportStatusLabels[row.STATUS] || row.STATUS || 'Mới',
        result,
        has_report: completed && Boolean(row.RESULT_LINK),
        has_input: canDownloadInput(row),
    }
}

const isExportingTasks = ref(false)
const handleExportTasks = async () => {
    if (isExportingTasks.value || hasDrafts.value) return
    const rows = tableData.value.filter(row => row.KEYID && !row.isNew).map(exportTaskRow)
    if (!rows.length) {
        ElMessage.warning('Trang hiện tại không có hồ sơ để xuất Excel.')
        return
    }
    isExportingTasks.value = true
    try {
        const downloadBase = new URL(`${FASTAPI_BASE_URL}/mep_payment`, window.location.href).href
        const res = await axios.post(`${downloadBase}/export_tasks`,
            { rows, download_base: downloadBase }, { responseType: 'blob' })
        saveReportBlob(res.data, 'Danh_sach_MEP.xlsx')
        ElMessage.success(`Đã xuất ${rows.length} hồ sơ trên trang hiện tại.`)
    } catch (err) {
        ElMessage.error(await reportDownloadError(err, 'Không thể xuất danh sách hồ sơ.'))
    } finally {
        isExportingTasks.value = false
    }
}

// 11. TIẾP NHẬN UPLOAD FILE EXCEL
const handleUploadExcel = async (file, row) => {
    if (!canUpload.value) {
        ElMessage.warning('Bạn không có quyền tải file lên để AI đối soát.')
        return
    }

    if (!row || !row.KEYID) {
        ElMessage.warning("Vui lòng lưu thông tin Số Công Việc (KEYID) trước khi tải file!")
        return
    }

    if (!file.name.endsWith('.xlsx') && !file.name.endsWith('.xlsm')) {
        ElMessage.error("Chỉ chấp nhận file Excel (.xlsx / .xlsm)")
        return
    }

    if (file.size && file.size > MAX_UPLOAD_SIZE_MB * 1024 * 1024) {
        ElMessage.error(`Dung lượng file (${(file.size / (1024 * 1024)).toFixed(1)}MB) vượt quá giới hạn cho phép ${MAX_UPLOAD_SIZE_MB}MB!`)
        return
    }

    const uploader = loginUserDisplay.value || loginUserName.value || 'Kỹ sư MEP'
    const formData = new FormData()
    formData.append("file", file.raw)
    formData.append("KEYID", row.KEYID)
    if (row.PAYMENT_MONTH) {
        formData.append("payment_month", row.PAYMENT_MONTH)
    }
    formData.append("uploader_name", uploader)
    formData.append("user_id", loginKnoxId.value || '')
    if (userRoles.value && userRoles.value.length > 0) {
        formData.append("roles", userRoles.value.join(','))
    }

    pendingUploads.value.add(row.KEYID)
    row.PIC = uploader
    row.STATUS = 'RUNNING'
    row.PROGRESS = 5
    row.REASON = 'Đang đẩy file lên AI Worker...'
    kpiStats.value.running = (kpiStats.value.running || 0) + 1

    // Đồng bộ cả đối tượng trong bảng và currentTask trong modal dialog nếu đang mở
    if (currentTask.value && currentTask.value.KEYID === row.KEYID) {
        currentTask.value.PIC = uploader
        currentTask.value.STATUS = 'RUNNING'
        currentTask.value.PROGRESS = 5
        currentTask.value.REASON = 'Đang đẩy file lên AI Worker...'
    }
    const targetRow = tableData.value.find(r => r.KEYID === row.KEYID)
    if (targetRow && targetRow !== row) {
        targetRow.PIC = uploader
        targetRow.STATUS = 'RUNNING'
        targetRow.PROGRESS = 5
        targetRow.REASON = 'Đang đẩy file lên AI Worker...'
    }

    startSmartPollingIfNeeded()
    loadKpiSummary()

    try {
        const res = await axios.post(`${FASTAPI_BASE_URL}/mep_payment/upload`, formData)
        if (res.data.status === 'error') throw new Error(res.data.message || 'Tải file lên thất bại.')
        row.HAS_INPUT_FILE = 1
        const savedRow = tableData.value.find(r => r.KEYID === row.KEYID)
        if (savedRow) savedRow.HAS_INPUT_FILE = 1
        ElMessage.success(res.data.message || "Tải lên thành công! AI đang bóc tách ngầm.")
        startSmartPollingIfNeeded()
        loadKpiSummary()
    } catch (err) {
        row.STATUS = 'WAITING'
        row.PROGRESS = 0
        row.REASON = 'Lỗi upload file'

        if (currentTask.value && currentTask.value.KEYID === row.KEYID) {
            currentTask.value.STATUS = 'WAITING'
            currentTask.value.PROGRESS = 0
            currentTask.value.REASON = 'Lỗi upload file'
        }
        const targetRow = tableData.value.find(r => r.KEYID === row.KEYID)
        if (targetRow && targetRow !== row) {
            targetRow.STATUS = 'WAITING'
            targetRow.PROGRESS = 0
            targetRow.REASON = 'Lỗi upload file'
        }

        stopSmartPolling()
        ElMessage.error("Lỗi khi kết nối Worker: " + (err.response?.data?.detail || err.message))
    } finally {
        pendingUploads.value.delete(row.KEYID)
    }
}

// 12. DUYỆT / TỪ CHỐI (REVIEW WORKFLOW - LƯU CỘT REVIEW_BY BẰNG KNOX_ID)
const handleReview = async (row, decision, note = '') => {
    if (!canEdit.value) {
        ElMessage.error('Bạn không có quyền phê duyệt hồ sơ.')
        return
    }

    try {
        // Lưu vào Database bằng Knox ID (ví dụ: vhung99.nguyen), nếu chưa có Knox ID thì fallback sang PIC / Engineer
        const reviewerKnoxId = loginKnoxId.value || row.PIC || 'Engineer'
        const reviewNote = note || row.REVIEW_NOTE || ''
        await axios.post(`${FASTAPI_BASE_URL}/mep_payment/review`, {
            keyid: row.KEYID,
            decision: decision,
            note: reviewNote,
            reviewer: reviewerKnoxId,
            user_id: loginKnoxId.value || '',
            roles: userRoles.value || []
        })
        row.REVIEW_DECISION = decision
        row.REVIEW_BY = reviewerKnoxId
        if (reviewNote) row.REVIEW_NOTE = reviewNote
        const displayName = loginUserName.value ? `${loginUserName.value} (${reviewerKnoxId})` : reviewerKnoxId
        ElMessage.success(`Đã lưu quyết định: ${decision} (Người duyệt: ${displayName})`)
    } catch (err) {
        ElMessage.error("Lỗi lưu quyết định duyệt: " + (err.response?.data?.detail || err.message))
    }
}

// 13. TỰ ĐỘNG NHẬN DIỆN VÀ ĐỒNG BỘ THEME (DARK / LIGHT MODE DỰA TRÊN COMPUTER MODE & PORTAL)
const isDarkMode = ref(true)
let mediaQueryWatcher = null
let themeDomObserver = null

const checkTheme = () => {
    if (typeof window === 'undefined') return
    const isHtmlDark = document.documentElement.classList.contains('dark') || document.body.classList.contains('dark')
    const isHtmlLight = document.documentElement.classList.contains('light') || document.body.classList.contains('light')
    const isPrefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches

    if (isHtmlDark) {
        isDarkMode.value = true
    } else if (isHtmlLight) {
        isDarkMode.value = false
    } else {
        isDarkMode.value = !!isPrefersDark
    }
}

// Vòng đời
onMounted(() => {
    _userInfo.value = getUserInfo()
    checkTheme()
    loadUserPermissions()

    const viewport = tableViewport.value
    tableWidth.value = viewport.clientWidth
    if (typeof ResizeObserver !== 'undefined') {
        tableResizeObserver = new ResizeObserver(([entry]) => {
            tableWidth.value = entry.contentRect.width
        })
        tableResizeObserver.observe(viewport)
    }

    // Lắng nghe thay đổi theme từ hệ điều hành / trình duyệt máy tính (Computer OS Mode)
    if (window.matchMedia) {
        mediaQueryWatcher = window.matchMedia('(prefers-color-scheme: dark)')
        if (mediaQueryWatcher.addEventListener) {
            mediaQueryWatcher.addEventListener('change', checkTheme)
        } else if (mediaQueryWatcher.addListener) {
            mediaQueryWatcher.addListener(checkTheme)
        }
    }

    // Lắng nghe thay đổi class trên thẻ <html> hoặc <body> từ OneAI Portal
    if (typeof MutationObserver !== 'undefined') {
        themeDomObserver = new MutationObserver(() => {
            checkTheme()
        })
        themeDomObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
        themeDomObserver.observe(document.body, { attributes: true, attributeFilter: ['class'] })
    }

    handleReload()
})

onUnmounted(() => {
    tableResizeObserver?.disconnect()
    clearTimeout(searchTimer)
    searchRevision++
    stopSmartPolling()
    if (mediaQueryWatcher) {
        if (mediaQueryWatcher.removeEventListener) {
            mediaQueryWatcher.removeEventListener('change', checkTheme)
        } else if (mediaQueryWatcher.removeListener) {
            mediaQueryWatcher.removeListener(checkTheme)
        }
    }
    if (themeDomObserver) {
        themeDomObserver.disconnect()
    }
})

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const handlePageChange = (p) => { if (!hasDrafts.value) { page.value = p; loadData() } }
const handleSizeChange = (s) => { if (!hasDrafts.value) { pageSize.value = s; page.value = 1; loadData() } }
const goFirst = () => { if (!hasDrafts.value && page.value > 1) { page.value = 1; loadData(); } }
const goLast = () => { if (!hasDrafts.value && page.value < totalPages.value) { page.value = totalPages.value; loadData(); } }

watch(searchKeyword, scheduleSearch)

watch(selectedMonth, () => {
    page.value = 1
    handleReload()
})

watch(selectedStatus, (newVal) => {
    page.value = 1
    if (!newVal || newVal === 'ALL') {
        activeKpiFilter.value = 'ALL'
    } else {
        activeKpiFilter.value = newVal
    }
    loadKpiSummary()
    loadTotal()
    loadData()
})
</script>

<style scoped src="./operation.css"></style>
