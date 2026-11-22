from .notice_views import NoticeBaseView
from .student_progress import progress_response


class StudentProgressView(NoticeBaseView):
    http_method_names = ['get','head','options']

    def get(self,request,student_id):
        return progress_response(request,student_id)
